"""Versioned (v1.0) schema contracts and adapters for POC 01, 02, 04, 05, and 06."""

from __future__ import annotations

import hashlib
from pydantic import Field, HttpUrl

from .schemas import DemandMetadata, Evidence, FunnelSummary, Opportunity, ProductInput, SchemaVersion, StrictModel


class POC01ProductBrief(StrictModel):
    """Inbound contract from POC 01 (Product Intelligence)."""

    schema_version: SchemaVersion = "1.0"
    product_id: str = Field(min_length=1)
    product_name: str = Field(min_length=1)
    homepage_url: HttpUrl
    category: str = ""
    primary_market: str = "US"
    language: str = "en"
    verified_features: list[str] = Field(default_factory=list)
    icp_segments: list[str] = Field(default_factory=list)
    monetization_model: str | None = None
    growth_goal: str = "increase organic paying subscribers"
    available_hours: float = Field(default=10.0, gt=0)
    cash_budget: float = Field(default=0.0, ge=0)
    budget_currency: str = "INR"


def poc01_to_product_input(brief: POC01ProductBrief) -> ProductInput:
    return ProductInput(
        schema_version=brief.schema_version,
        product_id=brief.product_id,
        name=brief.product_name,
        url=brief.homepage_url,
        category=brief.category,
        market=brief.primary_market,
        language=brief.language,
        features=brief.verified_features,
        audience_hypotheses=brief.icp_segments,
        goal=brief.growth_goal,
        budget_currency=brief.budget_currency,
        cash_budget=brief.cash_budget,
        available_hours=brief.available_hours,
        monetization_model=brief.monetization_model,
    )


class POC02FunnelPayload(StrictModel):
    """Inbound subscription & organic acquisition telemetry from POC 02."""

    schema_version: SchemaVersion = "1.0"
    product_id: str = Field(min_length=1)
    cohort_window: str
    source_provenance: str
    organic_traffic: int | None = None
    attributed_first_opens: int | None = None
    activations: int | None = None
    paywall_views: int | None = None
    trial_starts: int | None = None
    paid_subscriptions: int | None = None
    day30_retention_rate: float | None = None
    attributed_revenue: float | None = None
    currency: str = "INR"
    top_channels: list[str] = Field(default_factory=list)
    attribution_notes: list[str] = Field(
        default_factory=lambda: ["Observational funnel metrics do not establish causal lift without an A/B or holdout test."]
    )


def poc02_to_funnel_summary(payload: POC02FunnelPayload) -> FunnelSummary:
    limits = list(payload.attribution_notes)
    if payload.day30_retention_rate is None or payload.attributed_revenue is None:
        limits.append("Missing retention/revenue values kept as null (never treated as zero).")
    return FunnelSummary(
        schema_version=payload.schema_version,
        product_id=payload.product_id,
        cohort_window=payload.cohort_window,
        source_provenance=payload.source_provenance,
        sessions=payload.organic_traffic,
        first_opens=payload.attributed_first_opens,
        activations=payload.activations,
        paid_conversions=payload.paid_subscriptions,
        top_channels=payload.top_channels,
        limitations=limits,
    )


def experiment_to_poc02_spec(opp: Opportunity) -> dict[str, object]:
    """Export POC 03 experiment instrumentation contract for POC 02 attribution."""
    exp = opp.experiment
    return {
        "schema_version": "1.0",
        "opportunity_id": opp.opportunity_id,
        "execution_eligible": opp.execution_eligible,
        "tracking_id": exp.tracking_id,
        "event_name": exp.poc02_event_name or f"poc03_{opp.opportunity_id}".replace("-", "_"),
        "funnel_stage": exp.poc02_funnel_stage,
        "attribution_window_days": exp.poc02_attribution_window_days,
        "primary_metric": exp.primary_metric,
        "leading_metric": exp.leading_metric,
        "baseline": exp.baseline,
        "success_criteria": exp.success_criteria,
        "rollback_or_stop_rule": exp.rollback_or_stop_rule,
        "attribution_caveat": "Track pre/post vs holdout where feasible; correlation alone does not prove causality.",
    }


class POC04KeywordSignal(StrictModel):
    keyword: str = Field(min_length=1)
    store: str = "app_store"
    current_rank: int | None = None
    competitor_rank: int | None = None
    review_mentions: int | None = Field(default=None, ge=1)
    market: str = "US"


class POC04KeywordGapInput(StrictModel):
    """Inbound contract from POC 04 (ASO & Keyword Intelligence)."""

    schema_version: SchemaVersion = "1.0"
    product_id: str = Field(min_length=1)
    signals: list[POC04KeywordSignal] = Field(default_factory=list)


def poc04_to_demand_evidence(payload: POC04KeywordGapInput) -> list[Evidence]:
    items: list[Evidence] = []
    for idx, sig in enumerate(payload.signals, start=1):
        excerpt = (
            f"ASO keyword '{sig.keyword}' ({sig.store}, market={sig.market}): "
            f"our_rank={sig.current_rank or 'unranked'}, competitor_rank={sig.competitor_rank or 'unknown'}, "
            f"review_mentions={sig.review_mentions or 'unspecified'}."
        )
        chash = hashlib.sha256(excerpt.encode("utf-8")).hexdigest()[:16]
        items.append(
            Evidence(
                evidence_id=f"ev-poc04-{idx:03d}",
                entity_id=payload.product_id,
                source_url=f"poc04://{sig.store}/{sig.keyword.replace(' ', '-')}",
                source_type="app_store_review" if sig.review_mentions else "listing",
                excerpt=excerpt,
                content_hash=chash,
                collection_method="poc04_aso_adapter",
                market=sig.market,
                demand_meta=DemandMetadata(
                    sample_size=sig.review_mentions,
                    reliability="high" if (sig.review_mentions or 0) >= 10 else "medium",
                    geo_relevance=sig.market,
                    is_isolated_complaint=bool(sig.review_mentions == 1),
                ),
                limitations=["ASO store keyword rank gap requires install-to-paid verification via POC 02."],
            )
        )
    return items


class POC05ChannelContext(StrictModel):
    """Inbound contract from POC 05 (Audience & Organic Channel Intelligence)."""

    schema_version: SchemaVersion = "1.0"
    verified_organic_channels: list[str] = Field(default_factory=list)
    prioritized_segments: list[str] = Field(default_factory=list)


def poc05_enrich_product_channels(product: ProductInput, ctx: POC05ChannelContext) -> ProductInput:
    channels = list(dict.fromkeys([*product.owned_channels, *ctx.verified_organic_channels]))
    audiences = list(dict.fromkeys([*product.audience_hypotheses, *ctx.prioritized_segments]))
    return product.model_copy(update={"owned_channels": channels, "audience_hypotheses": audiences})


class POC06StrategyHandoff(StrictModel):
    """Outbound contract to POC 06 (Core Growth Strategy Engine)."""

    schema_version: SchemaVersion = "1.0"
    run_id: str
    product_id: str
    executable_experiments: list[dict[str, object]] = Field(default_factory=list)
    research_backlog: list[str] = Field(default_factory=list)
    blocked_or_rejected: list[str] = Field(default_factory=list)
    handoff_note: str = "Only qualified and human execution-approved opportunities appear in executable_experiments."


def export_to_poc06_handoff(
    product: ProductInput,
    opportunities: list[Opportunity],
    run_id: str,
) -> POC06StrategyHandoff:
    executable: list[dict[str, object]] = []
    research_backlog: list[str] = []
    blocked: list[str] = []

    for opp in opportunities:
        if (
            opp.status == "qualified"
            and opp.execution_eligible
            and opp.experiment.approval_state in {"approved_for_execution", "approved"}
        ):
            executable.append(
                {
                    "opportunity_id": opp.opportunity_id,
                    "gap_type": opp.gap_type,
                    "hypothesis": opp.hypothesis,
                    "priority_score": opp.priority_score,
                    "audience": opp.audience,
                    "channel": opp.channel,
                    "experiment": opp.experiment.model_dump(mode="json"),
                    "poc02_tracking": experiment_to_poc02_spec(opp),
                }
            )
        elif opp.status == "rejected":
            blocked.append(opp.opportunity_id)
        else:
            research_backlog.append(opp.opportunity_id)

    return POC06StrategyHandoff(
        run_id=run_id,
        product_id=product.product_id,
        executable_experiments=executable,
        research_backlog=research_backlog,
        blocked_or_rejected=blocked,
    )

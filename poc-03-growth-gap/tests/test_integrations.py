"""Tests for POC 01, 02, 04, 05, and 06 versioned integration adapters and lifecycle boundaries."""

from growth_gap.collector import EvidenceRegistry
from growth_gap.engine import apply_approval_transition, validate_opportunity
from growth_gap.integrations import (
    POC01ProductBrief,
    POC02FunnelPayload,
    POC04KeywordGapInput,
    POC04KeywordSignal,
    POC05ChannelContext,
    export_to_poc06_handoff,
    poc01_to_product_input,
    poc02_to_funnel_summary,
    poc04_to_demand_evidence,
    poc05_enrich_product_channels,
)
from growth_gap.schemas import Experiment, Opportunity


def test_poc_01_02_04_05_06_adapters_preserve_invariants() -> None:
    brief = POC01ProductBrief(
        product_id="sleep-zen",
        product_name="SleepZen",
        homepage_url="https://sleepzen.example.com",
        category="consumer sleep meditation mobile app",
        primary_market="US",
        verified_features=["sleep stories", "breathwork"],
        icp_segments=["light sleepers"],
        monetization_model="$9.99/mo subscription",
    )
    prod = poc01_to_product_input(brief)
    prod = poc05_enrich_product_channels(
        prod,
        POC05ChannelContext(
            verified_organic_channels=["App Store ASO", "YouTube"],
            prioritized_segments=["night-shift workers"],
        ),
    )
    assert "App Store ASO" in prod.owned_channels
    assert "night-shift workers" in prod.audience_hypotheses

    funnel_payload = POC02FunnelPayload(
        product_id="sleep-zen",
        cohort_window="2026-11-01/2026-11-28",
        source_provenance="poc02_analytics_v1",
        organic_traffic=12000,
        attributed_first_opens=4200,
        activations=2100,
        paywall_views=1500,
        trial_starts=320,
        paid_subscriptions=145,
        day30_retention_rate=None,
        attributed_revenue=None,
        top_channels=["App Store ASO"],
    )
    funnel = poc02_to_funnel_summary(funnel_payload)
    assert funnel.paid_conversions == 145
    assert any("never treated as zero" in note for note in funnel.limitations)

    aso_ev = poc04_to_demand_evidence(
        POC04KeywordGapInput(
            product_id="sleep-zen",
            signals=[POC04KeywordSignal(keyword="bedtime timer app", store="app_store", current_rank=18, competitor_rank=3, review_mentions=22, market="US")],
        )
    )
    assert len(aso_ev) == 1
    assert aso_ev[0].demand_meta and aso_ev[0].demand_meta.sample_size == 22

    reg = EvidenceRegistry()
    obs = reg.add("comp-01", "https://comp.example.com", "website", "Competitor locks timer behind account wall", "test", evidence_id="ev-obs")
    dem = reg.add_existing(aso_ev[0])

    qual_raw = Opportunity(
        opportunity_id="opp-exec",
        gap_type="seo_aso",
        hypothesis="Target bedtime timer keyword via ASO metadata update",
        evidence_ids=[obs.evidence_id],
        demand_evidence_ids=[dem.evidence_id],
        audience="light sleepers",
        channel="App Store ASO",
        product_fit="verified breathwork timer",
        experiment=Experiment(
            action="Update App Store subtitle",
            deliverable="1 ASO test",
            target_segment="light sleepers",
            channel="App Store ASO",
            product_claim_verification="Verified",
            tracking_id="exp-sleep-01",
            poc02_event_name="poc03_sleep_zen_opp_exec",
            primary_metric="paid subscriptions",
            leading_metric="store page conversion",
            estimated_hours=4,
        ),
        impact=4,
        confidence=4,
        ease=4,
    )
    qual_val, _ = validate_opportunity(qual_raw, reg, prod)
    qual_approved = apply_approval_transition(qual_val, "approved_for_execution", registry=reg)

    rq_raw = qual_raw.model_copy(update={"opportunity_id": "opp-rq", "demand_evidence_ids": []})
    rq_val, _ = validate_opportunity(rq_raw, reg, prod)
    rq_approved = apply_approval_transition(rq_val, "approved_for_research", registry=reg)

    handoff = export_to_poc06_handoff(prod, [qual_approved, rq_approved], run_id="run-test-01")
    assert len(handoff.executable_experiments) == 1
    assert handoff.executable_experiments[0]["opportunity_id"] == "opp-exec"
    assert handoff.research_backlog == ["opp-rq"]

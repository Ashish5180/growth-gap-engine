"""Strict Pydantic v2 data contracts for POC 03."""

from datetime import datetime, timezone
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator


SchemaVersion = Literal["1.0"]
SourceType = Literal[
    "website",
    "sitemap",
    "listing",
    "trends",
    "authorized_review",
    "app_store_review",
    "community_thread",
    "youtube_public",
    "manual_note",
    "local_snapshot",
    "voc_excerpt",
]
ClaimStatus = Literal["observed", "inferred", "unknown"]
ClaimKind = Literal["factual_observation", "interpretation", "hypothesis"]
EntailmentLabel = Literal["supported", "partially_supported", "contradicted", "insufficient_evidence"]
CompetitorType = Literal["direct", "indirect", "substitute", "irrelevant", "unknown"]
GapType = Literal[
    "product_feature",
    "pricing_positioning",
    "audience",
    "content",
    "seo_aso",
    "distribution_channel",
    "conversion_friction",
    # Backward-compatible aliases from v1.0 runs
    "positioning",
    "distribution",
    "conversion",
    "pricing",
]
OpportunityStatus = Literal["qualified", "needs_review", "research_queue", "rejected"]
ApprovalState = Literal[
    "pending_approval",
    "approved_for_research",
    "approved_for_execution",
    "approved",
    "rejected",
]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CompetitorRelevanceRubric(StrictModel):
    category_score: int = Field(default=0, ge=0, le=20)
    functionality_score: int = Field(default=0, ge=0, le=20)
    audience_score: int = Field(default=0, ge=0, le=15)
    problem_score: int = Field(default=0, ge=0, le=15)
    geography_score: int = Field(default=0, ge=0, le=10)
    business_model_score: int = Field(default=0, ge=0, le=10)
    pricing_segment_score: int = Field(default=0, ge=0, le=10)
    total_score: int = Field(default=0, ge=0, le=100)
    classification: CompetitorType = "unknown"
    reasoning: str = ""
    evidence_ids: list[str] = Field(default_factory=list)


class DemandMetadata(StrictModel):
    sample_size: int | None = None
    reliability: Literal["high", "medium", "low"] = "medium"
    geo_relevance: str | None = None
    freshness_days: int | None = Field(default=None, ge=0)
    is_isolated_complaint: bool = False
    is_duplicate: bool = False


class ProductInput(StrictModel):
    schema_version: SchemaVersion = "1.0"
    product_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    url: HttpUrl
    category: str = ""
    market: str = Field(min_length=1)
    language: str = "en"
    features: list[str] = Field(default_factory=list)
    audience_hypotheses: list[str] = Field(default_factory=list)
    goal: str = Field(min_length=1)
    budget_currency: str = "INR"
    cash_budget: float = 0
    available_hours: float = Field(gt=0)
    monetization_model: str | None = None
    owned_channels: list[str] = Field(default_factory=list)

    @field_validator("cash_budget")
    @classmethod
    def non_negative_budget(cls, v: float) -> float:
        if v < 0:
            raise ValueError("cash_budget cannot be negative")
        return v


class FunnelSummary(StrictModel):
    """Optional POC 02 aggregate funnel contract; never treat missing metrics as zero."""

    schema_version: SchemaVersion = "1.0"
    product_id: str
    cohort_window: str
    source_provenance: str
    sessions: int | None = None
    first_opens: int | None = None
    activations: int | None = None
    paid_conversions: int | None = None
    top_channels: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class SearchHit(StrictModel):
    title: str
    url: str
    snippet: str = ""
    query: str = ""
    source: str = "manual"


class Candidate(StrictModel):
    schema_version: SchemaVersion = "1.0"
    competitor_id: str
    name: str
    url: str
    domain: str
    competitor_type: CompetitorType = "unknown"
    relevance_reason: str = ""
    relevance_rubric: CompetitorRelevanceRubric | None = None
    source_urls: list[str] = Field(default_factory=list)
    confirmed: bool = False
    fetch_status: str = "untested"


class Evidence(StrictModel):
    schema_version: SchemaVersion = "1.0"
    evidence_id: str
    entity_id: str
    source_url: str
    source_type: SourceType
    retrieved_at: str = Field(default_factory=utc_now_iso)
    published_at: str | None = None
    excerpt: str
    content_hash: str
    collection_method: str
    market: str | None = None
    demand_meta: DemandMetadata | None = None
    limitations: list[str] = Field(default_factory=list)


class CollectionError(StrictModel):
    entity_id: str
    url: str
    reason: str
    status_code: int | None = None


class PricingInfo(StrictModel):
    amount: float | None = None
    currency: str | None = None
    period: str | None = None
    market: str | None = None
    trial_model: str | None = None
    signup_friction: str | None = None


class Claim(StrictModel):
    text: str
    evidence_ids: list[str] = Field(default_factory=list)
    supporting_quote: str | None = None
    status: ClaimStatus = "unknown"
    claim_kind: ClaimKind = "factual_observation"
    entailment: EntailmentLabel = "insufficient_evidence"
    entailment_reason: str | None = None


class LLMSemanticVerdict(BaseModel):
    claim_index: int
    entailment: EntailmentLabel
    claim_kind: ClaimKind = "factual_observation"
    reason: str = ""


class LLMSemanticBatch(BaseModel):
    verdicts: list[LLMSemanticVerdict] = Field(default_factory=list)


class CompetitorProfile(StrictModel):
    schema_version: SchemaVersion = "1.0"
    competitor_id: str
    name: str
    url: str
    type: CompetitorType = "unknown"
    relevance_reason: str = ""
    relevance_rubric: CompetitorRelevanceRubric | None = None
    positioning: str | None = None
    audiences: list[str] = Field(default_factory=list)
    features: list[str] = Field(default_factory=list)
    pricing: PricingInfo | None = None
    observed_channels: list[str] = Field(default_factory=list)
    content_topics: list[str] = Field(default_factory=list)
    claims: list[Claim] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class LLMProfileExtraction(BaseModel):
    """Schema passed to Ollama for single-competitor extraction."""

    positioning: str | None = None
    audiences: list[str] = Field(default_factory=list)
    features: list[str] = Field(default_factory=list)
    pricing: PricingInfo | None = None
    observed_channels: list[str] = Field(default_factory=list)
    content_topics: list[str] = Field(default_factory=list)
    claims: list[Claim] = Field(default_factory=list)


class MatrixCell(StrictModel):
    value: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    status: ClaimStatus = "unknown"


class ComparisonMatrix(StrictModel):
    schema_version: SchemaVersion = "1.0"
    product_id: str
    dimensions: list[str]
    rows: dict[str, dict[str, MatrixCell]]


class Experiment(StrictModel):
    action: str
    deliverable: str
    target_segment: str = ""
    channel: str = ""
    product_claim_verification: str
    tracking_id: str
    poc02_event_name: str = ""
    poc02_attribution_window_days: int = Field(default=28, ge=1)
    poc02_funnel_stage: str = "activation_and_paid_conversion"
    primary_metric: str
    leading_metric: str
    success_criteria: str = ""
    baseline: float | None = None
    observation_days: int = Field(default=28, ge=1)
    estimated_hours: float = Field(gt=0)
    cash_cost: float = Field(default=0, ge=0)
    currency: str = "INR"
    owner: str = "human_reviewer"
    prerequisites: list[str] = Field(default_factory=list)
    rollback_or_stop_rule: str = "Pause if activation or paid conversion drops >10% over 7 days."
    approval_state: ApprovalState = "pending_approval"


class Opportunity(StrictModel):
    schema_version: SchemaVersion = "1.0"
    opportunity_id: str
    gap_type: GapType
    hypothesis: str
    evidence_ids: list[str] = Field(default_factory=list)
    demand_evidence_ids: list[str] = Field(default_factory=list)
    audience: str
    channel: str
    product_fit: str
    competitor_weakness_evidence: str = ""
    independent_demand_evidence: str = ""
    audience_reachability: str = ""
    execution_feasibility: str = ""
    organic_paid_contribution: str = ""
    experiment: Experiment
    impact: int = Field(ge=1, le=5)
    confidence: int = Field(ge=1, le=5)
    ease: int = Field(ge=1, le=5)
    impact_justification: str = ""
    confidence_justification: str = ""
    ease_justification: str = ""
    priority_score: int = Field(default=1, ge=1, le=125)
    status: OpportunityStatus = "needs_review"
    execution_eligible: bool = False
    eligibility_reasons: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class LLMOpportunityDraft(BaseModel):
    gap_type: GapType
    hypothesis: str
    evidence_ids: list[str] = Field(default_factory=list)
    demand_evidence_ids: list[str] = Field(default_factory=list)
    audience: str
    channel: str
    product_fit: str
    competitor_weakness_evidence: str = ""
    independent_demand_evidence: str = ""
    audience_reachability: str = ""
    execution_feasibility: str = ""
    organic_paid_contribution: str = ""
    action: str
    deliverable: str
    product_claim_verification: str
    primary_metric: str
    leading_metric: str
    success_criteria: str = ""
    observation_days: int = 28
    estimated_hours: float = 4.0
    impact: int = 3
    confidence: int = 2
    ease: int = 3
    impact_justification: str = ""
    confidence_justification: str = ""
    ease_justification: str = ""
    limitations: list[str] = Field(default_factory=list)


class LLMGapBatch(BaseModel):
    opportunities: list[LLMOpportunityDraft] = Field(default_factory=list)


class ValidationResult(StrictModel):
    opportunity_id: str
    valid: bool
    status: OpportunityStatus
    reasons: list[str] = Field(default_factory=list)


class RunManifest(StrictModel):
    schema_version: SchemaVersion = "1.0"
    run_id: str
    product_id: str
    started_at: str
    completed_at: str
    elapsed_seconds: float
    search_provider: str
    llm_provider: str
    llm_model: str
    prompt_versions: dict[str, str]
    search_calls_used: int
    pages_fetched: int
    llm_calls_used: int
    collection_errors: list[CollectionError] = Field(default_factory=list)
    llm_errors: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class LabeledClaimCase(StrictModel):
    claim_id: str
    claim_text: str
    evidence_id: str
    supporting_quote: str | None = None
    expected_supported: bool
    expected_entailment: EntailmentLabel | None = None
    claim_kind: ClaimKind = "factual_observation"


class LLMDiscoveryCandidate(BaseModel):
    name: str
    url: str
    competitor_type: CompetitorType = "direct"
    relevance_reason: str = ""
    relevance_score: int | None = None
    category_match: str = ""
    audience_match: str = ""


class LLMDiscoveryBatch(BaseModel):
    candidates: list[LLMDiscoveryCandidate] = Field(default_factory=list)


class EvaluationReport(StrictModel):
    schema_version: SchemaVersion = "1.0"
    total_claims: int
    valid_reference_count: int
    valid_reference_rate: float
    supported_count: int
    supported_rate: float
    semantic_correct_count: int = 0
    semantic_correct_rate: float = 0.0
    unsupported_claim_rate: float = 0.0
    invented_numeric_count: int
    passed_gates: bool
    failures: list[str] = Field(default_factory=list)

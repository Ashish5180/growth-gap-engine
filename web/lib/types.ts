export type ClaimStatus = "observed" | "inferred" | "unknown";
export type ApprovalState =
  | "pending_approval"
  | "approved_for_research"
  | "approved_for_execution"
  | "approved"
  | "rejected";
export type OpportunityStatus = "qualified" | "needs_review" | "research_queue" | "rejected";

export interface CollectionError {
  entity_id: string;
  url: string;
  reason: string;
  status_code: number | null;
}

export interface RunManifest {
  schema_version: string;
  run_id: string;
  product_id: string;
  started_at: string;
  completed_at: string;
  elapsed_seconds: number;
  search_provider: string;
  llm_provider: string;
  llm_model: string;
  prompt_versions: Record<string, string>;
  search_calls_used: number;
  pages_fetched: number;
  llm_calls_used: number;
  collection_errors: CollectionError[];
  llm_errors: string[];
  limitations: string[];
}

export interface EvidenceItem {
  schema_version: string;
  evidence_id: string;
  entity_id: string;
  source_url: string;
  source_type: string;
  retrieved_at: string;
  published_at: string | null;
  excerpt: string;
  content_hash: string;
  collection_method: string;
  market: string | null;
  limitations: string[];
}

export interface ClaimItem {
  text: string;
  evidence_ids: string[];
  supporting_quote: string | null;
  status: ClaimStatus;
}

export interface PricingInfo {
  amount: number | null;
  currency: string | null;
  period: string | null;
  market: string | null;
  trial_model: string | null;
  signup_friction: string | null;
}

export interface CompetitorProfile {
  competitor_id: string;
  name: string;
  url: string;
  type: string;
  relevance_reason: string;
  positioning: string | null;
  audiences: string[];
  features: string[];
  pricing: PricingInfo | null;
  observed_channels: string[];
  content_topics: string[];
  claims: ClaimItem[];
  limitations: string[];
}

export interface MatrixCell {
  value: string | null;
  evidence_ids: string[];
  status: ClaimStatus;
}

export interface ComparisonMatrix {
  schema_version: string;
  product_id: string;
  dimensions: string[];
  rows: Record<string, Record<string, MatrixCell>>;
}

export interface Experiment {
  action: string;
  deliverable: string;
  target_segment?: string;
  channel?: string;
  product_claim_verification: string;
  tracking_id: string;
  poc02_event_name?: string;
  poc02_attribution_window_days?: number;
  poc02_funnel_stage?: string;
  primary_metric: string;
  leading_metric: string;
  success_criteria?: string;
  baseline: number | null;
  observation_days: number;
  estimated_hours: number;
  cash_cost: number;
  currency: string;
  owner: string;
  prerequisites?: string[];
  rollback_or_stop_rule?: string;
  approval_state: ApprovalState;
}

export interface Opportunity {
  opportunity_id: string;
  gap_type: string;
  hypothesis: string;
  evidence_ids: string[];
  demand_evidence_ids: string[];
  audience: string;
  channel: string;
  product_fit: string;
  competitor_weakness_evidence?: string;
  independent_demand_evidence?: string;
  audience_reachability?: string;
  execution_feasibility?: string;
  organic_paid_contribution?: string;
  experiment: Experiment;
  impact: number;
  confidence: number;
  ease: number;
  impact_justification?: string;
  confidence_justification?: string;
  ease_justification?: string;
  priority_score: number;
  status: OpportunityStatus;
  execution_eligible?: boolean;
  eligibility_reasons?: string[];
  limitations: string[];
}

export interface OpportunitiesFile {
  active: Opportunity[];
  research_queue: Opportunity[];
  rejected: Opportunity[];
}

export interface EvaluationReport {
  schema_version: string;
  total_claims: number;
  valid_reference_count: number;
  valid_reference_rate: number;
  supported_count: number;
  supported_rate: number;
  invented_numeric_count: number;
  passed_gates: boolean;
  failures: string[];
}

export interface RunSummary {
  run_id: string;
  product_id: string;
  started_at: string;
  elapsed_seconds: number;
  llm_provider: string;
  llm_model: string;
  active_count: number;
  research_count: number;
  error_count: number;
  approved_count: number;
  passed_gates: boolean | null;
}

export interface RunDetail {
  manifest: RunManifest;
  evidence: EvidenceItem[];
  competitors: CompetitorProfile[];
  comparison: ComparisonMatrix;
  opportunities: OpportunitiesFile;
  report_md: string;
  evaluation: EvaluationReport | null;
}

export interface DefaultRunTemplate {
  product: {
    product_id: string;
    name: string;
    url: string;
    category: string;
    market: string;
    goal: string;
    features: string[];
    audience_hypotheses: string[];
    monetization_model: string;
    owned_channels: string[];
    available_hours: number;
    cash_budget: number;
    budget_currency: string;
  };
  competitors: Array<{
    name: string;
    url: string;
    competitor_type: "direct" | "indirect";
    fallback_text?: string;
  }>;
  voc_note: string;
}

export interface DiscoveredCandidate {
  competitor_id: string;
  name: string;
  url: string;
  domain: string;
  competitor_type: "direct" | "indirect" | "unknown";
  relevance_reason: string;
  fetch_status?: string;
}

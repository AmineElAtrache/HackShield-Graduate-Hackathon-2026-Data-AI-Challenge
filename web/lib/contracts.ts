export const fixtureIds = ["CLM-SYN-001", "CLM-SYN-002", "CLM-SYN-003", "CLM-SYN-004"] as const;

export type Route = "automatic" | "human_review" | "fraud_review";
export type ReviewStatus = "pending" | "evidence_requested" | "superseded";

export interface Evidence {
  evidence_id: string;
  source_type: string;
  source_ref: string;
  claim: string;
  confidence: number;
  attributes: Record<string, unknown>;
}

export interface ReviewEvent {
  action: string;
  actor: string;
  reason: string;
  created_at: string;
  previous_status: ReviewStatus;
  new_status: ReviewStatus;
  revision: number;
}

export interface ReviewState {
  status: ReviewStatus;
  revision: number;
  events: ReviewEvent[];
}

export interface ReviewItem {
  run_id: string;
  claim_id: string;
  route: Route;
  created_at: string;
  status: ReviewStatus;
  revision: number;
}

export interface VisionDetection {
  region_index: number;
  damage_type: string;
  bbox_xyxy: [number, number, number, number];
  detector_score: number;
  model_version: string;
}

export interface VisionObservation {
  region_index: number | null;
  vehicle_part: string;
  damage_type: string;
  visible_severity: "minor" | "moderate" | "severe" | "unknown";
  strategy: "targeted_crop" | "full_image";
  model_version: string;
}

export interface VisionResult {
  schema_version: 1;
  run_id: string;
  attachment_id: string;
  profile: "fixture" | "replay" | "live";
  image_sha256?: string | null;
  status: "ok" | "low_quality" | "no_detection" | "timeout" | "model_unavailable" | "extraction_failed";
  width: number | null;
  height: number | null;
  quality_reasons: string[];
  detections: VisionDetection[];
  semantic_observations: VisionObservation[];
  elapsed_ms: number | null;
}

export interface PhotoAttachment {
  attachment_id: string;
  content_type: "image/jpeg" | "image/png" | "image/webp";
  width: number;
  height: number;
  vision: VisionResult | null;
}

export interface ClaimRun {
  run_id: string;
  created_at: string;
  decision: {
    claim_id: string;
    snapshot_id?: string;
    decision: "covered" | "not_covered" | "undetermined";
    route: Route;
    route_reasons: string[];
    fraud_risk: string;
    fraud_score: number;
    eligible_amount_cents: number | null;
    citations: string[];
    explanation: string;
    profile: string;
  };
  evidence_store: {
    evidences: Evidence[];
    consistency: { status: string; issues: string[] };
  };
  document?: {
    attachment_id: string;
    status: string;
    reason: string | null;
  } | null;
  photo?: PhotoAttachment | null;
  audio?: {
    attachment_id: string;
    content_type: "audio/wav";
    sample_rate: 16000 | 24000;
    duration_ms: number;
  } | null;
  review: ReviewState | null;
  predecessor_run_id?: string | null;
  successor_run_id?: string | null;
  verification?: {
    status: "verified";
    isolation: "container" | "process";
  } | null;
  model_stages?: Record<string, string> | null;
  model_calls?: {
    stage: string;
    model: string;
    isolation: "process" | "container";
    status: string;
    duration_ms: number;
    prompt_tokens: number | null;
    completion_tokens: number | null;
  }[];
  proposal_rejection_reason?: string | null;
  semantic_assessment?: {
    scope_relation: "compatible" | "unrelated" | "uncertain" | "insufficient";
    scope_evidence_ids: string[];
    applicable_clause_ids: string[];
    material_conflicts: string[];
  } | null;
  retrieval?: RetrievalReport | null;
}

export type RetrievalMethod = "bm25" | "dense" | "hybrid";

export interface RetrievalReport {
  status: "retrieved" | "retrieval_miss";
  method: RetrievalMethod;
  requested_method: RetrievalMethod;
  corpus_sha256: string;
  top_k: number;
  hits: {
    clause_id: string;
    title: string;
    rank: number;
    score: number;
    bm25_rank: number | null;
    dense_rank: number | null;
  }[];
  approved_clause_ids: string[];
  missing_clause_ids: string[];
  duration_ms: number;
}

export const retrievalMethodLabels: Record<RetrievalMethod, string> = {
  bm25: "BM25",
  dense: "E5 dense",
  hybrid: "BM25 + E5 (RRF)",
};

export const routeLabels: Record<Route, string> = {
  automatic: "Automatic",
  human_review: "Human review",
  fraud_review: "Fraud review",
};

export function words(value: string): string {
  return value.replaceAll("_", " ");
}

const clock = new Intl.DateTimeFormat("en-GB", {
  dateStyle: "medium",
  timeStyle: "short",
  timeZone: "Africa/Casablanca",
});

export function formatTime(value: string): string {
  const timestamp = new Date(value);
  return Number.isNaN(timestamp.getTime()) ? value : clock.format(timestamp);
}

export function formatPayout(cents: number): string {
  return new Intl.NumberFormat("en-IE", { style: "currency", currency: "EUR" }).format(cents / 100);
}

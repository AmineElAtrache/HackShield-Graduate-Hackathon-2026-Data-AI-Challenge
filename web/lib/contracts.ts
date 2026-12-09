export type Route = "automatic" | "human_review" | "fraud_review";
export type ReviewStatus = "pending" | "evidence_requested";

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

export interface ClaimRun {
  run_id: string;
  created_at: string;
  decision: {
    claim_id: string;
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
  review: ReviewState | null;
  verification?: {
    status: "verified";
    isolation: "container" | "process";
  } | null;
  model_stages?: Record<string, string> | null;
}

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

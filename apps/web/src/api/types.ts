import type { components } from "@pr-reviewer/api-types";

// Re-export OpenAPI domain schemas
export type ReviewView = components["schemas"]["ReviewView"];
export type ReviewCreate = components["schemas"]["ReviewCreate"];
export type ReviewAdvanceCommand =
  components["schemas"]["ReviewAdvanceCommand"];
export type ReviewSummary = components["schemas"]["ReviewSummary"];
export type Finding = components["schemas"]["Finding"];
export type FindingCategory = components["schemas"]["FindingCategory"];
export type Severity = components["schemas"]["Severity"];
export type HealthResponse = components["schemas"]["HealthResponse"];
export type GuidelineView = components["schemas"]["GuidelineView"];
export type GuidelineCreate = components["schemas"]["GuidelineCreate"];
export type GitHubReviewCreate = components["schemas"]["GitHubReviewCreate"];

// Client-side SSE stream event types
export interface BaseStreamEvent {
  review_id: string;
  timestamp: string;
}

export interface NodeStartEvent extends BaseStreamEvent {
  event: "node_start";
  node: string;
}

export interface FindingDiscoveredEvent extends BaseStreamEvent {
  event: "finding_discovered";
  finding: Finding;
}

export interface AwaitingApprovalEvent extends BaseStreamEvent {
  event: "awaiting_approval";
  summary: ReviewSummary | Record<string, unknown>;
}

export interface CompletedEvent extends BaseStreamEvent {
  event: "completed";
  summary: ReviewSummary | Record<string, unknown>;
  findings_count: number;
  approval_status?: "approved" | "rejected" | "modified";
  action_results?: Array<{ action: string; status: string; code?: string }>;
}

export interface ErrorEvent extends BaseStreamEvent {
  event: "error";
  detail: string;
  code: string;
}

export type ReviewStreamEvent =
  | NodeStartEvent
  | FindingDiscoveredEvent
  | AwaitingApprovalEvent
  | CompletedEvent
  | ErrorEvent;

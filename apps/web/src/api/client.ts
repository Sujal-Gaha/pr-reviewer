import { apiFetch } from "./http";
import type {
  GitHubReviewCreate,
  GuidelineCreate,
  GuidelineView,
  HealthResponse,
  ReviewAdvanceCommand,
  ReviewCreate,
  ReviewView,
} from "./types";

export const api = {
  /**
   * Health status endpoint verifying DB and Ollama readiness.
   */
  async getHealth(): Promise<HealthResponse> {
    return apiFetch<HealthResponse>("/api/health");
  },

  /**
   * List recent code review sessions.
   */
  async listReviews(limit: number = 50): Promise<ReviewView[]> {
    return apiFetch<ReviewView[]>(`/api/reviews?limit=${limit}`);
  },

  /**
   * Retrieve full details of a review session.
   */
  async getReview(id: string): Promise<ReviewView> {
    return apiFetch<ReviewView>(`/api/reviews/${id}`);
  },

  /**
   * Initiate a new review session from a direct unified diff.
   */
  async createReview(payload: ReviewCreate): Promise<ReviewView> {
    return apiFetch<ReviewView>("/api/reviews", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  /**
   * Ingest a GitHub pull request and launch review.
   */
  async createGitHubReview(payload: GitHubReviewCreate): Promise<ReviewView> {
    return apiFetch<ReviewView>("/api/github/reviews", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  /**
   * Resume review execution from human approval gate with decision.
   */
  async advanceReview(
    id: string,
    command: ReviewAdvanceCommand,
  ): Promise<ReviewView> {
    return apiFetch<ReviewView>(`/api/reviews/${id}/advance`, {
      method: "POST",
      body: JSON.stringify(command),
    });
  },

  /**
   * List all stored coding guidelines.
   */
  async listGuidelines(): Promise<GuidelineView[]> {
    return apiFetch<GuidelineView[]>("/api/guidelines");
  },

  /**
   * Ingest a new coding standard document.
   */
  async createGuideline(payload: GuidelineCreate): Promise<GuidelineView> {
    return apiFetch<GuidelineView>("/api/guidelines", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  /**
   * Remove a guideline from vector storage and SQLite.
   */
  async deleteGuideline(id: string): Promise<void> {
    return apiFetch<void>(`/api/guidelines/${id}`, {
      method: "DELETE",
    });
  },
};

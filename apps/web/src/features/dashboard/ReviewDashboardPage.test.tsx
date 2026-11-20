import { fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../../api/client";
import type { HealthResponse, ReviewView } from "../../api/types";
import { renderWithProviders } from "../../test/renderWithProviders";
import { ReviewDashboardPage } from "./ReviewDashboardPage";

describe("ReviewDashboardPage Feature Tests", () => {
  const mockHealth: HealthResponse = {
    status: "ok",
    version: "0.1.0",
    model: "qwen2.5-coder:7b",
    database: "connected",
    ollama: "reachable",
  };

  const mockReviews: ReviewView[] = [
    {
      id: "rev-101",
      title: "Auth Refactor PR",
      source_type: "local_diff",
      status: "awaiting_approval",
      raw_diff_hash: "hash123",
      risk_score: "high",
      created_at: "2026-11-20T10:00:00Z",
      findings: [
        {
          id: "f-1",
          review_id: "rev-101",
          category: "security",
          severity: "high",
          file_path: "src/auth.py",
          line_start: 12,
          line_end: 15,
          title: "Unsalted Hash Password",
          description: "Use bcrypt or argon2",
          confidence_score: 0.95,
          status: "open",
          dedupe_fingerprint: "fp-1",
        },
      ],
      summary: {
        overall_risk: "high",
        score: 72,
        executive_summary: "Review summary for Auth Refactor.",
      },
    },
  ];

  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(api, "getHealth").mockResolvedValue(mockHealth);
    vi.spyOn(api, "listReviews").mockResolvedValue(mockReviews);
  });

  it("renders health banner and review session history", async () => {
    renderWithProviders(<ReviewDashboardPage />);

    expect(await screen.findByText("System Status: OK")).toBeInTheDocument();
    expect(screen.getByText(/qwen2\.5-coder:7b/)).toBeInTheDocument();

    expect(await screen.findByText("Auth Refactor PR")).toBeInTheDocument();
    expect(screen.getByText("awaiting approval")).toBeInTheDocument();
    expect(screen.getByText("Risk: high")).toBeInTheDocument();
  });

  it("opens New Review dialog and submits unified diff", async () => {
    const user = userEvent.setup();
    const createSpy = vi.spyOn(api, "createReview").mockResolvedValueOnce({
      id: "rev-new-1",
      title: "New Feature Review",
      source_type: "local_diff",
      status: "pending",
      raw_diff_hash: "h-new",
    });

    renderWithProviders(<ReviewDashboardPage />);

    const startBtn = await screen.findByRole("button", {
      name: /Start New Review/i,
    });
    await user.click(startBtn);

    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Start New Review" }),
    ).toBeInTheDocument();

    const titleInput = screen.getByLabelText("Review Session Title");
    fireEvent.change(titleInput, { target: { value: "New Feature Review" } });

    const diffInput = screen.getByLabelText("Unified Diff Content");
    fireEvent.change(diffInput, {
      target: { value: 'diff --git a/app.py b/app.py\n+print("hello")' },
    });

    const launchBtn = screen.getByRole("button", { name: /Launch Review/i });
    await user.click(launchBtn);

    await waitFor(() => {
      expect(createSpy).toHaveBeenCalledWith({
        title: "New Feature Review",
        source_type: "local_diff",
        raw_diff: 'diff --git a/app.py b/app.py\n+print("hello")',
      });
    });
  });

  it("submits a GitHub PR review via the modal", async () => {
    const user = userEvent.setup();
    const ghCreateSpy = vi
      .spyOn(api, "createGitHubReview")
      .mockResolvedValueOnce({
        id: "rev-gh-1",
        title: "GitHub PR Review",
        source_type: "github_pr",
        status: "pending",
        raw_diff_hash: "h-gh",
      });

    renderWithProviders(<ReviewDashboardPage />);

    const startBtn = await screen.findByRole("button", {
      name: /Start New Review/i,
    });
    await user.click(startBtn);

    const ghTab = screen.getByRole("tab", { name: /GitHub Pull Request/i });
    await user.click(ghTab);

    const prUrlInput = screen.getByLabelText("GitHub Pull Request URL");
    fireEvent.change(prUrlInput, {
      target: { value: "https://github.com/org/repo/pull/42" },
    });

    const launchBtn = screen.getByRole("button", {
      name: /Ingest & Launch Review/i,
    });
    await user.click(launchBtn);

    await waitFor(() => {
      expect(ghCreateSpy).toHaveBeenCalledWith({
        pr_url: "https://github.com/org/repo/pull/42",
      });
    });
  });
});

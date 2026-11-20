import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../../api/client";
import type { ReviewView } from "../../api/types";
import { ApprovalModal } from "./ApprovalModal";

describe("ApprovalModal (DoD #3 Strict Zero-Posting)", () => {
  const localDiffReview: ReviewView = {
    id: "rev-local-1",
    title: "Local Diff Review",
    source_type: "local_diff",
    status: "awaiting_approval",
    raw_diff_hash: "hash1",
    summary: {
      overall_risk: "medium",
      score: 80,
      executive_summary: "Clean diff with minor maintainability notes.",
    },
    findings: [],
  };

  const githubPrReview: ReviewView = {
    id: "rev-gh-1",
    title: "GitHub PR Review",
    source_type: "github_pr",
    status: "awaiting_approval",
    raw_diff_hash: "hash2",
    summary: {
      overall_risk: "high",
      score: 65,
      executive_summary: "PR has security findings.",
    },
    findings: [
      {
        id: "f-gh-1",
        review_id: "rev-gh-1",
        category: "security",
        severity: "high",
        file_path: "auth.py",
        line_start: 10,
        line_end: 12,
        title: "Hardcoded Token",
        description: "Token found",
        confidence_score: 0.95,
        status: "open",
        dedupe_fingerprint: "fp-gh",
      },
    ],
  };

  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("displays strict zero-posting warning banner (DoD #3)", () => {
    render(
      <ApprovalModal
        isOpen={true}
        onClose={vi.fn()}
        review={localDiffReview}
      />,
    );

    expect(
      screen.getByText("Strict Zero-Posting Without Approval (DoD #3)"),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        /External mutations, report exports, and review comment publishing to GitHub are strictly held/,
      ),
    ).toBeInTheDocument();
  });

  it("hides post_github checkbox for local_diff review sessions", () => {
    render(
      <ApprovalModal
        isOpen={true}
        onClose={vi.fn()}
        review={localDiffReview}
      />,
    );

    expect(screen.getByText(/export_markdown/)).toBeInTheDocument();
    expect(screen.queryByText(/post_github/)).not.toBeInTheDocument();
  });

  it("shows post_github checkbox for github_pr reviews with default UNCHECKED", () => {
    render(
      <ApprovalModal isOpen={true} onClose={vi.fn()} review={githubPrReview} />,
    );

    const ghCheckbox = screen.getByRole("checkbox", {
      name: /post_github/i,
    }) as HTMLInputElement;
    expect(ghCheckbox).toBeInTheDocument();
    expect(ghCheckbox.checked).toBe(false);
  });

  it("submits approve command with selected actions to advance endpoint", async () => {
    const user = userEvent.setup();
    const advanceSpy = vi.spyOn(api, "advanceReview").mockResolvedValueOnce({
      ...localDiffReview,
      status: "completed",
    });
    const handleSuccess = vi.fn();
    const handleClose = vi.fn();

    render(
      <ApprovalModal
        isOpen={true}
        onClose={handleClose}
        review={localDiffReview}
        onSuccess={handleSuccess}
      />,
    );

    const feedbackInput = screen.getByLabelText(
      /Reviewer Notes \/ Human Feedback/i,
    );
    fireEvent.change(feedbackInput, {
      target: { value: "LGTM with minor nits" },
    });

    const confirmBtn = screen.getByRole("button", {
      name: /Confirm Decision & Resume Pipeline/i,
    });
    await user.click(confirmBtn);

    await waitFor(() => {
      expect(advanceSpy).toHaveBeenCalledWith("rev-local-1", {
        action: "approve",
        approved_actions: ["export_markdown"],
        feedback: "LGTM with minor nits",
        modified_summary: null,
      });
      expect(handleSuccess).toHaveBeenCalled();
      expect(handleClose).toHaveBeenCalled();
    });
  });
});

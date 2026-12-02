import React, { useState } from "react";
import { api } from "../../api/client";
import type { ReviewAdvanceCommand, ReviewView } from "../../api/types";
import { Alert } from "../../components/ui/Alert";
import { Button } from "../../components/ui/Button";
import { Modal } from "../../components/ui/Modal";
import { Textarea } from "../../components/ui/Textarea";

export interface ApprovalModalProps {
  isOpen: boolean;
  onClose: () => void;
  review: ReviewView;
  onSuccess?: (updated: ReviewView) => void;
}

export function ApprovalModal({ isOpen, onClose, review, onSuccess }: ApprovalModalProps) {
  const [decision, setDecision] = useState<"approve" | "reject" | "modify">("approve");
  const [exportMarkdown, setExportMarkdown] = useState(true);
  const [postGithub, setPostGithub] = useState(false);
  const [feedback, setFeedback] = useState("");
  const [modifiedSummaryText, setModifiedSummaryText] = useState(
    review.summary?.executive_summary || review.summary_markdown || ""
  );
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const isGitHubReview = review.source_type === "github_pr";
  const nonDismissedFindingsCount = review.findings?.filter((f) => f.status !== "dismissed").length ?? 0;

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setIsSubmitting(true);
    setErrorMessage(null);

    const approvedActions: string[] = [];
    if (exportMarkdown) approvedActions.push("export_markdown");
    if (isGitHubReview && postGithub) approvedActions.push("post_github");

    const command: ReviewAdvanceCommand = {
      action: decision,
      approved_actions: approvedActions,
      feedback: feedback.trim() || null,
      modified_summary:
        decision === "modify"
          ? {
              overall_risk: review.summary?.overall_risk || "low",
              score: review.summary?.score ?? 100,
              executive_summary: modifiedSummaryText,
              key_recommendations: review.summary?.key_recommendations ?? [],
              category_breakdown: review.summary?.category_breakdown ?? {},
            }
          : null,
    };

    try {
      const updated = await api.advanceReview(review.id, command);
      onSuccess?.(updated);
      onClose();
    } catch (err: unknown) {
      const msg =
        err instanceof Error
          ? err.message
          : "Failed to submit review approval command. A conflict or invalid state occurred.";
      setErrorMessage(msg);
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <Modal
      isOpen={isOpen}
      onClose={onClose}
      title="Human Approval Barrier"
      description="Authorize review finalization and control external side-effect execution."
      maxWidth="xl"
      isLoading={isSubmitting}
    >
      <form onSubmit={handleSubmit} className="space-y-5">
        {/* Strict Zero-Posting Warning Banner (DoD #3) */}
        <Alert variant="warning" title="Strict Zero-Posting Without Approval (DoD #3)">
          External mutations, report exports, and review comment publishing to GitHub are strictly held until you
          explicitly authorize this decision. No actions are executed without human consent.
        </Alert>

        {errorMessage && (
          <Alert variant="destructive" title="Approval Gate Error">
            {errorMessage}
          </Alert>
        )}

        {/* Decision Selection */}
        <fieldset className="space-y-2">
          <legend className="text-xs font-semibold text-foreground/80 uppercase tracking-wider">Review Decision</legend>
          <div className="grid grid-cols-3 gap-2.5">
            <button
              type="button"
              onClick={() => setDecision("approve")}
              className={`p-3 rounded-lg border text-left cursor-pointer transition min-h-[48px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ${
                decision === "approve"
                  ? "bg-emerald-50 dark:bg-emerald-950/60 border-emerald-500/80 text-foreground ring-1 ring-emerald-500/40"
                  : "bg-card border-border text-foreground/80 hover:bg-accent"
              }`}
            >
              <span className="block text-sm font-semibold text-emerald-700 dark:text-emerald-400">Approve</span>
              <span className="block text-[11px] text-muted-foreground mt-0.5">Publish approved actions</span>
            </button>

            <button
              type="button"
              onClick={() => setDecision("modify")}
              className={`p-3 rounded-lg border text-left cursor-pointer transition min-h-[48px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ${
                decision === "modify"
                  ? "bg-sky-50 dark:bg-sky-950/60 border-sky-500/80 text-foreground ring-1 ring-sky-500/40"
                  : "bg-card border-border text-foreground/80 hover:bg-accent"
              }`}
            >
              <span className="block text-sm font-semibold text-sky-700 dark:text-sky-400">Modify</span>
              <span className="block text-[11px] text-muted-foreground mt-0.5">Edit summary before posting</span>
            </button>

            <button
              type="button"
              onClick={() => setDecision("reject")}
              className={`p-3 rounded-lg border text-left cursor-pointer transition min-h-[48px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ${
                decision === "reject"
                  ? "bg-rose-50 dark:bg-rose-950/60 border-rose-500/80 text-foreground ring-1 ring-rose-500/40"
                  : "bg-card border-border text-foreground/80 hover:bg-accent"
              }`}
            >
              <span className="block text-sm font-semibold text-rose-700 dark:text-rose-400">Reject</span>
              <span className="block text-[11px] text-muted-foreground mt-0.5">Halt without external actions</span>
            </button>
          </div>
        </fieldset>

        {/* External Actions Selection */}
        {decision !== "reject" && (
          <fieldset className="space-y-2">
            <legend className="text-xs font-semibold text-foreground/80 uppercase tracking-wider">
              Permitted External Side Effects
            </legend>
            <div className="space-y-2.5 bg-background/60 border border-border p-3.5 rounded-xl">
              <label className="flex items-start gap-3 cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={exportMarkdown}
                  onChange={(e) => setExportMarkdown(e.target.checked)}
                  className="mt-1 h-4 w-4 rounded border-border bg-card text-primary focus:ring-ring"
                />
                <div>
                  <span className="text-xs font-semibold text-foreground">
                    export_markdown (Export Markdown Report to Disk)
                  </span>
                  <p className="text-[11px] text-muted-foreground leading-normal">
                    Writes structured markdown analysis and findings summary to the local data directory.
                  </p>
                </div>
              </label>

              {isGitHubReview && (
                <label className="flex items-start gap-3 cursor-pointer select-none pt-2 border-t border-border/80">
                  <input
                    type="checkbox"
                    checked={postGithub}
                    onChange={(e) => setPostGithub(e.target.checked)}
                    className="mt-1 h-4 w-4 rounded border-border bg-card text-primary focus:ring-ring"
                  />
                  <div>
                    <span className="text-xs font-semibold text-rose-800 dark:text-rose-300">
                      post_github (Publish Review Comments to GitHub PR)
                    </span>
                    <p className="text-[11px] text-muted-foreground leading-normal">
                      Publishes line-level review comments for <strong>{nonDismissedFindingsCount}</strong> active
                      findings to GitHub via the GitHub REST API.
                    </p>
                  </div>
                </label>
              )}
            </div>
          </fieldset>
        )}

        {/* Modify Summary Editor */}
        {decision === "modify" && (
          <Textarea
            label="Adjust Executive Summary Narrative"
            rows={5}
            value={modifiedSummaryText}
            onChange={(e) => setModifiedSummaryText(e.target.value)}
            placeholder="Edited review executive summary..."
            required
          />
        )}

        {/* Human Reviewer Feedback */}
        <Textarea
          label="Reviewer Notes / Human Feedback (Optional)"
          rows={3}
          value={feedback}
          onChange={(e) => setFeedback(e.target.value)}
          placeholder="e.g. Approved with security review follow-up required..."
        />

        <div className="pt-2 flex items-center justify-end gap-3">
          <Button variant="outline" onClick={onClose} disabled={isSubmitting}>
            Cancel
          </Button>
          <Button type="submit" variant={decision === "reject" ? "destructive" : "primary"} isLoading={isSubmitting}>
            Confirm Decision & Resume Pipeline
          </Button>
        </div>
      </form>
    </Modal>
  );
}

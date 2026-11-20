import React, { useState } from "react";
import { useNavigate } from "react-router";
import { api } from "../../api/client";
import { Alert } from "../../components/ui/Alert";
import { Button } from "../../components/ui/Button";
import { Input } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { Tabs } from "../../components/ui/Tabs";
import { Textarea } from "../../components/ui/Textarea";

export interface NewReviewModalProps {
  isOpen: boolean;
  onClose: () => void;
}

export function NewReviewModal({ isOpen, onClose }: NewReviewModalProps) {
  const navigate = useNavigate();
  const [activeTab, setActiveTab] = useState<"diff" | "github">("diff");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  // Direct Unified Diff state
  const [diffTitle, setDiffTitle] = useState("Code Review");
  const [rawDiff, setRawDiff] = useState("");

  // GitHub PR state
  const [ghTitle, setGhTitle] = useState("");
  const [prUrl, setPrUrl] = useState("");
  const [owner, setOwner] = useState("");
  const [repo, setRepo] = useState("");
  const [pullNumber, setPullNumber] = useState<number | "">("");

  function handleFileUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;

    const reader = new FileReader();
    reader.onload = (event) => {
      const text = event.target?.result as string;
      if (text) {
        setRawDiff(text);
        if (diffTitle === "Code Review") {
          setDiffTitle(`Review: ${file.name.replace(/\.(diff|patch)$/, "")}`);
        }
      }
    };
    reader.readAsText(file);
  }

  async function handleSubmitDiff(e: React.FormEvent) {
    e.preventDefault();
    if (!rawDiff.trim()) {
      setErrorMessage("Diff content cannot be empty.");
      return;
    }

    setIsSubmitting(true);
    setErrorMessage(null);

    try {
      const result = await api.createReview({
        title: diffTitle.trim() || "Code Review",
        source_type: "local_diff",
        raw_diff: rawDiff,
      });
      onClose();
      navigate(`/reviews/${result.id}`);
    } catch (err: unknown) {
      const msg =
        err instanceof Error ? err.message : "Failed to create review session";
      setErrorMessage(msg);
    } finally {
      setIsSubmitting(false);
    }
  }

  async function handleSubmitGitHub(e: React.FormEvent) {
    e.preventDefault();
    setIsSubmitting(true);
    setErrorMessage(null);

    try {
      const payload = prUrl.trim()
        ? {
            pr_url: prUrl.trim(),
          }
        : {
            owner: owner.trim() || undefined,
            repo: repo.trim() || undefined,
            pull_number: pullNumber !== "" ? Number(pullNumber) : undefined,
          };

      if (!prUrl.trim() && (!owner.trim() || !repo.trim() || !pullNumber)) {
        setErrorMessage(
          "Please provide either a full PR URL or Owner, Repo, and PR Number.",
        );
        setIsSubmitting(false);
        return;
      }

      const result = await api.createGitHubReview(payload);
      onClose();
      navigate(`/reviews/${result.id}`);
    } catch (err: unknown) {
      const msg =
        err instanceof Error ? err.message : "Failed to ingest GitHub PR";
      setErrorMessage(msg);
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <Modal
      isOpen={isOpen}
      onClose={onClose}
      title="Start New Review"
      description="Analyze code changes with parallel specialists (Correctness, Security, Maintainability)."
      maxWidth="xl"
      isLoading={isSubmitting}
    >
      <div className="space-y-5">
        <Tabs
          items={[
            { id: "diff", label: "Unified Diff Paste / Upload" },
            { id: "github", label: "GitHub Pull Request" },
          ]}
          activeTab={activeTab}
          onChange={(id) => {
            setActiveTab(id as "diff" | "github");
            setErrorMessage(null);
          }}
        />

        {errorMessage && (
          <Alert variant="destructive" title="Submission Error">
            {errorMessage}
          </Alert>
        )}

        {activeTab === "diff" ? (
          <form onSubmit={handleSubmitDiff} className="space-y-4">
            <Input
              label="Review Session Title"
              value={diffTitle}
              onChange={(e) => setDiffTitle(e.target.value)}
              placeholder="e.g. Auth Refactoring & Token Validation"
              required
            />

            <div>
              <div className="flex items-center justify-between mb-1.5">
                <label
                  htmlFor="raw-diff-input"
                  className="text-xs font-medium text-slate-300"
                >
                  Unified Diff Content
                </label>
                <label className="text-xs text-emerald-400 hover:text-emerald-300 cursor-pointer font-medium focus-within:ring-2 focus-within:ring-emerald-500 rounded px-1">
                  Upload .diff / .patch file
                  <input
                    type="file"
                    accept=".diff,.patch,text/plain"
                    className="sr-only"
                    onChange={handleFileUpload}
                  />
                </label>
              </div>
              <Textarea
                id="raw-diff-input"
                rows={10}
                value={rawDiff}
                onChange={(e) => setRawDiff(e.target.value)}
                placeholder="diff --git a/app.py b/app.py&#10;index 123..456 100644&#10;--- a/app.py&#10;+++ b/app.py&#10;@@ -10,4 +10,5 @@..."
                required
              />
              <p className="text-[11px] text-slate-400 mt-1">
                Any API keys, passwords, or cloud credentials will be scrubbed
                automatically with [REDACTED_SECRET].
              </p>
            </div>

            <div className="pt-2 flex justify-end gap-3">
              <Button
                variant="outline"
                onClick={onClose}
                disabled={isSubmitting}
              >
                Cancel
              </Button>
              <Button type="submit" variant="primary" isLoading={isSubmitting}>
                Launch Review
              </Button>
            </div>
          </form>
        ) : (
          <form onSubmit={handleSubmitGitHub} className="space-y-4">
            <Input
              label="Review Session Title (Optional)"
              value={ghTitle}
              onChange={(e) => setGhTitle(e.target.value)}
              placeholder="e.g. PR #42 Review"
            />

            <Input
              label="GitHub Pull Request URL"
              value={prUrl}
              onChange={(e) => setPrUrl(e.target.value)}
              placeholder="https://github.com/owner/repository/pull/123 or owner/repo#123"
            />

            <div className="relative flex py-2 items-center">
              <div className="flex-grow border-t border-slate-800" />
              <span className="flex-shrink mx-3 text-xs text-slate-400 uppercase font-semibold">
                Or Enter Explicit Coordinates
              </span>
              <div className="flex-grow border-t border-slate-800" />
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <Input
                label="Owner / Org"
                value={owner}
                onChange={(e) => setOwner(e.target.value)}
                placeholder="facebook"
              />
              <Input
                label="Repository"
                value={repo}
                onChange={(e) => setRepo(e.target.value)}
                placeholder="react"
              />
              <Input
                label="PR Number"
                type="number"
                min={1}
                value={pullNumber}
                onChange={(e) =>
                  setPullNumber(
                    e.target.value ? parseInt(e.target.value, 10) : "",
                  )
                }
                placeholder="1024"
              />
            </div>

            <Alert variant="info">
              The pull request is fetched <strong>read-only</strong>. No
              comments will ever be posted to GitHub without explicit human
              approval at the gate (Strict Zero-Posting Barrier).
            </Alert>

            <div className="pt-2 flex justify-end gap-3">
              <Button
                variant="outline"
                onClick={onClose}
                disabled={isSubmitting}
              >
                Cancel
              </Button>
              <Button type="submit" variant="primary" isLoading={isSubmitting}>
                Ingest & Launch Review
              </Button>
            </div>
          </form>
        )}
      </div>
    </Modal>
  );
}

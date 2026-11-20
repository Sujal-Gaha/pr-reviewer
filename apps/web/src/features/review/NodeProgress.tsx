export interface NodeProgressProps {
  activeNode: string | null;
  activeNodes: string[];
  completedNodes: string[];
  className?: string;
}

interface StepDef {
  id: string;
  label: string;
  description: string;
}

const PIPELINE_STEPS: StepDef[] = [
  {
    id: "ingest_diff",
    label: "Ingest Diff",
    description: "Parse changes & validate source",
  },
  {
    id: "parse_and_redact",
    label: "Secret Scrub",
    description: "Mask tokens with [REDACTED_SECRET]",
  },
  {
    id: "retrieve_guidelines",
    label: "Guidelines",
    description: "ChromaDB semantic search",
  },
  {
    id: "review_specialists",
    label: "Parallel LLM",
    description: "Correctness, Security, Maintainability",
  },
  {
    id: "validate_locations",
    label: "Location Check",
    description: "Prune hallucinated line citations",
  },
  {
    id: "deduplicate_and_rank",
    label: "Deduplicate",
    description: "Fingerprint merge & severity sort",
  },
  {
    id: "static_analysis_compare",
    label: "Static Analysis",
    description: "Corroborate with Ruff & Bandit",
  },
  {
    id: "synthesize_report",
    label: "Synthesis",
    description: "Executive summary & risk score",
  },
  {
    id: "human_approval_gate",
    label: "Approval Gate",
    description: "Checkpoint human barrier",
  },
  {
    id: "finish",
    label: "Completed",
    description: "Final report & durable records",
  },
];

export function NodeProgress({
  activeNode,
  activeNodes,
  completedNodes,
  className = "",
}: NodeProgressProps) {
  function getStepStatus(stepId: string): "active" | "completed" | "pending" {
    if (completedNodes.includes(stepId)) return "completed";
    if (activeNode === stepId || activeNodes.includes(stepId)) return "active";

    // Group parallel specialists
    if (
      stepId === "review_specialists" &&
      (activeNodes.includes("review_correctness") ||
        activeNodes.includes("review_security") ||
        activeNodes.includes("review_maintainability"))
    ) {
      return "active";
    }

    if (
      stepId === "review_specialists" &&
      completedNodes.includes("review_correctness") &&
      completedNodes.includes("review_security") &&
      completedNodes.includes("review_maintainability")
    ) {
      return "completed";
    }

    return "pending";
  }

  const currentStep = PIPELINE_STEPS.find((s) => s.id === activeNode);

  return (
    <div
      className={`bg-slate-900/60 border border-slate-800 rounded-xl p-4 shadow-sm ${className}`}
    >
      <div className="flex items-center justify-between mb-3">
        <h4 className="text-xs font-semibold text-slate-300 uppercase tracking-wider">
          Analysis Pipeline Progress
        </h4>

        {/* Screen Reader Live Region */}
        <div
          role="status"
          aria-live="polite"
          className="text-xs text-slate-400"
        >
          {activeNode ? (
            <span className="flex items-center gap-1.5 text-emerald-400">
              <span className="h-2 w-2 rounded-full bg-emerald-400 animate-ping" />
              Active: {currentStep?.label || activeNode}
            </span>
          ) : completedNodes.includes("finish") ? (
            <span className="text-emerald-400 font-medium">
              Pipeline Complete
            </span>
          ) : (
            <span>Ready / Idle</span>
          )}
        </div>
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-5 md:grid-cols-10 gap-2">
        {PIPELINE_STEPS.map((step, idx) => {
          const status = getStepStatus(step.id);

          return (
            <div
              key={step.id}
              className={`flex flex-col p-2 rounded-lg border text-center transition-all ${
                status === "completed"
                  ? "bg-emerald-950/30 border-emerald-500/40 text-emerald-300"
                  : status === "active"
                    ? "bg-sky-950/50 border-sky-500/60 text-sky-200 ring-2 ring-sky-500/30"
                    : "bg-slate-900/40 border-slate-800/80 text-slate-400 opacity-60"
              }`}
            >
              <div className="flex items-center justify-center mb-1">
                {status === "completed" ? (
                  <svg
                    className="w-4 h-4 text-emerald-400"
                    fill="none"
                    viewBox="0 0 24 24"
                    stroke="currentColor"
                    strokeWidth={2.5}
                    aria-hidden="true"
                  >
                    <path
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      d="M5 13l4 4L19 7"
                    />
                  </svg>
                ) : status === "active" ? (
                  <svg
                    className="w-4 h-4 text-sky-400 animate-spin"
                    fill="none"
                    viewBox="0 0 24 24"
                    aria-hidden="true"
                  >
                    <circle
                      className="opacity-25"
                      cx="12"
                      cy="12"
                      r="10"
                      stroke="currentColor"
                      strokeWidth="4"
                    />
                    <path
                      className="opacity-75"
                      fill="currentColor"
                      d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z"
                    />
                  </svg>
                ) : (
                  <span className="text-[10px] font-bold text-slate-600">
                    {idx + 1}
                  </span>
                )}
              </div>
              <span className="text-[11px] font-semibold truncate leading-tight">
                {step.label}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

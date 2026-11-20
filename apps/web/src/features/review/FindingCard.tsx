import { useState } from "react";
import type { Finding } from "../../api/types";
import { Markdown } from "../../components/Markdown";
import { Badge } from "../../components/ui/Badge";

export interface FindingCardProps {
  finding: Finding;
  className?: string;
  isInline?: boolean;
}

export function FindingCard({
  finding,
  className = "",
  isInline = false,
}: FindingCardProps) {
  const [isExpanded, setIsExpanded] = useState(!isInline);

  const lineRangeStr =
    finding.line_start === 0 && finding.line_end === 0
      ? "File-level"
      : finding.line_start === finding.line_end
        ? `L${finding.line_start}`
        : `L${finding.line_start}–${finding.line_end}`;

  const confidencePct = Math.round((finding.confidence_score ?? 0.8) * 100);

  return (
    <div
      className={`border rounded-xl transition-all ${
        finding.severity === "critical"
          ? "bg-rose-950/20 border-rose-500/40 hover:border-rose-500/60"
          : finding.severity === "high"
            ? "bg-amber-950/20 border-amber-500/40 hover:border-amber-500/60"
            : "bg-slate-900/60 border-slate-800 hover:border-slate-700"
      } ${className}`}
    >
      <div
        className="p-4 flex flex-col gap-2 cursor-pointer select-none"
        onClick={() => setIsExpanded(!isExpanded)}
        role="button"
        tabIndex={0}
        aria-expanded={isExpanded}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            setIsExpanded(!isExpanded);
          }
        }}
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant={finding.severity} size="sm">
              {finding.severity}
            </Badge>
            <Badge variant={finding.category} size="sm">
              {finding.category}
            </Badge>

            {finding.corroborated_by_tool && (
              <Badge
                variant="neutral"
                size="sm"
                className="bg-emerald-950/80 text-emerald-300 border-emerald-500/40"
              >
                Verified: {finding.corroborated_by_tool}
              </Badge>
            )}

            <span className="text-xs font-mono text-slate-400 bg-slate-950/80 px-2 py-0.5 rounded border border-slate-800">
              {finding.file_path}:{lineRangeStr}
            </span>
          </div>

          <div className="flex items-center gap-2 text-xs text-slate-400">
            <span>Confidence: {confidencePct}%</span>
            <span className="text-slate-600">|</span>
            <span className="text-[11px] font-semibold uppercase">
              {finding.status}
            </span>
            <svg
              className={`w-4 h-4 text-slate-400 transition-transform ${isExpanded ? "rotate-180" : ""}`}
              fill="none"
              viewBox="0 0 24 24"
              stroke="currentColor"
              strokeWidth={2}
              aria-hidden="true"
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M19 9l-7 7-7-7"
              />
            </svg>
          </div>
        </div>

        <h4 className="text-sm font-semibold text-white leading-tight mt-1">
          {finding.title}
        </h4>
      </div>

      {isExpanded && (
        <div className="px-4 pb-4 pt-1 border-t border-slate-800/80 space-y-3 text-xs">
          <div>
            <h5 className="font-semibold text-slate-300 uppercase tracking-wider text-[11px] mb-1">
              Description & Risk
            </h5>
            <Markdown content={finding.description} />
          </div>

          {finding.code_snippet && (
            <div>
              <h5 className="font-semibold text-slate-300 uppercase tracking-wider text-[11px] mb-1">
                Referenced Code
              </h5>
              <pre className="bg-slate-950 p-3 rounded-lg border border-slate-800 text-xs font-mono text-slate-200 overflow-x-auto">
                {finding.code_snippet}
              </pre>
            </div>
          )}

          {finding.suggestion && (
            <div>
              <h5 className="font-semibold text-emerald-400 uppercase tracking-wider text-[11px] mb-1 flex items-center gap-1">
                <svg
                  className="w-3.5 h-3.5"
                  fill="none"
                  viewBox="0 0 24 24"
                  stroke="currentColor"
                  strokeWidth={2}
                  aria-hidden="true"
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    d="M13 10V3L4 14h7v7l9-11h-7z"
                  />
                </svg>
                Actionable Suggestion / Remediation
              </h5>
              <Markdown content={finding.suggestion} />
            </div>
          )}
        </div>
      )}
    </div>
  );
}

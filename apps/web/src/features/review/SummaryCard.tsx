import type { ReviewSummary } from "../../api/types";
import { Markdown } from "../../components/Markdown";
import { Badge } from "../../components/ui/Badge";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "../../components/ui/Card";

export interface SummaryCardProps {
  summary?: ReviewSummary | null;
  summaryMarkdown?: string | null;
  riskScore?: string | null;
}

export function SummaryCard({
  summary,
  summaryMarkdown,
  riskScore,
}: SummaryCardProps) {
  const overallRisk = (
    summary?.overall_risk ||
    riskScore ||
    "low"
  ).toLowerCase() as "critical" | "high" | "medium" | "low";

  const score = summary?.score ?? 100;
  const breakdown = summary?.category_breakdown ?? {};

  return (
    <Card className="border-slate-800">
      <CardHeader className="flex flex-row items-center justify-between pb-3">
        <div>
          <CardTitle className="text-base font-bold text-white">
            Executive Review Summary
          </CardTitle>
          <p className="text-xs text-slate-400 mt-0.5">
            Synthesized code quality and security analysis report.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <Badge variant={overallRisk} size="md">
            Risk: {overallRisk}
          </Badge>
          <div className="flex items-baseline gap-1 bg-slate-800 px-3 py-1 rounded-md border border-slate-700">
            <span className="text-xs text-slate-400">Score:</span>
            <span
              className={`text-sm font-bold ${
                score >= 80
                  ? "text-emerald-400"
                  : score >= 60
                    ? "text-yellow-400"
                    : "text-rose-400"
              }`}
            >
              {score}/100
            </span>
          </div>
        </div>
      </CardHeader>

      <CardContent className="space-y-4">
        {/* Category Breakdown Counters */}
        {Object.keys(breakdown).length > 0 && (
          <div className="flex flex-wrap items-center gap-2 pt-1 pb-2 border-b border-slate-800/80">
            <span className="text-xs text-slate-400 font-medium">
              Specialist Findings:
            </span>
            {breakdown.correctness !== undefined && (
              <Badge variant="correctness" size="sm">
                Correctness: {breakdown.correctness}
              </Badge>
            )}
            {breakdown.security !== undefined && (
              <Badge variant="security" size="sm">
                Security: {breakdown.security}
              </Badge>
            )}
            {breakdown.maintainability !== undefined && (
              <Badge variant="maintainability" size="sm">
                Maintainability: {breakdown.maintainability}
              </Badge>
            )}
          </div>
        )}

        {/* Narrative Summary */}
        <div className="text-sm">
          {summaryMarkdown ? (
            <Markdown content={summaryMarkdown} />
          ) : summary?.executive_summary ? (
            <Markdown content={summary.executive_summary} />
          ) : (
            <p className="text-xs text-slate-400 italic">
              No summary narrative available.
            </p>
          )}
        </div>

        {/* Key Recommendations */}
        {summary?.key_recommendations &&
          summary.key_recommendations.length > 0 && (
            <div className="bg-slate-950/60 border border-slate-800/80 rounded-xl p-4 mt-3">
              <h4 className="text-xs font-semibold text-slate-300 uppercase tracking-wider mb-2 flex items-center gap-1.5">
                <svg
                  className="w-4 h-4 text-emerald-400"
                  fill="none"
                  viewBox="0 0 24 24"
                  stroke="currentColor"
                  strokeWidth={2}
                  aria-hidden="true"
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z"
                  />
                </svg>
                Key Recommendations
              </h4>
              <ul className="space-y-1.5 text-xs text-slate-300 list-disc list-inside">
                {summary.key_recommendations.map((rec, idx) => (
                  <li key={idx} className="leading-relaxed">
                    {rec}
                  </li>
                ))}
              </ul>
            </div>
          )}
      </CardContent>
    </Card>
  );
}

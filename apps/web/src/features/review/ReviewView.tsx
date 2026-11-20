import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Link, useParams } from "react-router";
import { api } from "../../api/client";
import type {
  FindingCategory,
  ReviewView as ReviewViewType,
  Severity,
} from "../../api/types";
import { useReviewStream } from "../../api/useReviewStream";
import { Alert } from "../../components/ui/Alert";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { Card, CardContent } from "../../components/ui/Card";
import { Input } from "../../components/ui/Input";
import { Tabs } from "../../components/ui/Tabs";
import { ApprovalModal } from "./ApprovalModal";
import { DiffViewer } from "./DiffViewer";
import { FindingCard } from "./FindingCard";
import { NodeProgress } from "./NodeProgress";
import { SummaryCard } from "./SummaryCard";

export function ReviewView() {
  const { id } = useParams<{ id: string }>();
  const [activeTab, setActiveTab] = useState<"findings" | "diff">("findings");
  const [severityFilter, setSeverityFilter] = useState<Severity | "all">("all");
  const [categoryFilter, setCategoryFilter] = useState<FindingCategory | "all">(
    "all",
  );
  const [searchQuery, setSearchQuery] = useState("");
  const [isApprovalModalOpen, setIsApprovalModalOpen] = useState(false);

  const {
    data: review,
    isLoading,
    isError,
    refetch,
  } = useQuery<ReviewViewType>({
    queryKey: ["review", id],
    queryFn: () => api.getReview(id!),
    enabled: Boolean(id),
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === "completed" || status === "failed" ? false : 5000;
    },
  });

  // SSE Stream
  const stream = useReviewStream(id);

  const allFindings = useMemo(() => {
    return review?.findings ?? [];
  }, [review]);

  const filteredFindings = useMemo(() => {
    return allFindings.filter((f) => {
      if (severityFilter !== "all" && f.severity !== severityFilter)
        return false;
      if (categoryFilter !== "all" && f.category !== categoryFilter)
        return false;
      if (searchQuery.trim()) {
        const query = searchQuery.toLowerCase();
        const matchTitle = f.title.toLowerCase().includes(query);
        const matchDesc = f.description.toLowerCase().includes(query);
        const matchFile = f.file_path.toLowerCase().includes(query);
        if (!matchTitle && !matchDesc && !matchFile) return false;
      }
      return true;
    });
  }, [allFindings, severityFilter, categoryFilter, searchQuery]);

  if (isLoading) {
    return (
      <div className="space-y-6 animate-pulse">
        <div className="h-20 bg-slate-900/60 border border-slate-800 rounded-xl" />
        <div className="h-32 bg-slate-900/60 border border-slate-800 rounded-xl" />
        <div className="h-64 bg-slate-900/60 border border-slate-800 rounded-xl" />
      </div>
    );
  }

  if (isError || !review) {
    return (
      <Card className="my-8">
        <CardContent className="py-12 text-center">
          <h3 className="text-base font-semibold text-rose-300">
            Review session not found
          </h3>
          <p className="text-xs text-slate-400 mt-1 mb-4">
            The requested review session may not exist or the API server is
            unavailable.
          </p>
          <div className="flex items-center justify-center gap-3">
            <Link to="/">
              <Button variant="outline" size="sm">
                Back to Dashboard
              </Button>
            </Link>
            <Button variant="secondary" size="sm" onClick={() => refetch()}>
              Try Again
            </Button>
          </div>
        </CardContent>
      </Card>
    );
  }

  const isAwaitingApproval = review.status === "awaiting_approval";
  const isFailed = review.status === "failed";

  return (
    <div className="space-y-6 flex-1 flex flex-col">
      {/* Top Header */}
      <div className="bg-slate-900/60 border border-slate-800/90 rounded-2xl p-5 shadow-lg flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div className="space-y-1.5 min-w-0">
          <div className="flex items-center gap-2 text-xs text-slate-400">
            <Link
              to="/"
              className="hover:text-emerald-400 transition font-medium"
            >
              ← Reviews
            </Link>
            <span>/</span>
            <span className="font-mono text-slate-300">
              {review.id.slice(0, 8)}
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <h2 className="text-xl font-bold text-white tracking-tight truncate max-w-xl">
              {review.title}
            </h2>
            <Badge variant={review.status}>
              {review.status.replace("_", " ")}
            </Badge>
            {review.risk_score && (
              <Badge variant={review.risk_score as Severity}>
                Risk: {review.risk_score}
              </Badge>
            )}
          </div>
        </div>

        <div className="flex items-center gap-3 self-end md:self-center">
          {isAwaitingApproval && (
            <Button
              variant="primary"
              onClick={() => setIsApprovalModalOpen(true)}
              className="bg-purple-600 hover:bg-purple-500 shadow-md shadow-purple-600/20 animate-pulse"
            >
              <svg
                className="w-4 h-4 mr-1.5"
                fill="none"
                viewBox="0 0 24 24"
                stroke="currentColor"
                strokeWidth={2}
                aria-hidden="true"
              >
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  d="M9 12l2 2 4-4m5.618-4.016A11.955 11.955 0 0112 2.944a11.955 11.955 0 01-8.618 3.04A12.02 12.02 0 003 9c0 5.591 3.824 10.29 9 11.622 5.176-1.332 9-6.03 9-11.622 0-1.042-.133-2.052-.382-3.016z"
                />
              </svg>
              Resolve Approval Gate
            </Button>
          )}

          <Button
            variant="outline"
            size="sm"
            onClick={() => setIsApprovalModalOpen(true)}
          >
            Gate Status
          </Button>
        </div>
      </div>

      {/* Stream Error Alert if any */}
      {stream.error && (
        <Alert variant="destructive" title="Pipeline Stream Alert">
          {stream.error}
        </Alert>
      )}

      {isFailed && (
        <Alert variant="destructive" title="Review Execution Failed">
          Analysis encountered a fatal error during graph execution. Check
          terminal logs for detailed stacktrace.
        </Alert>
      )}

      {/* Real-time Stepper */}
      <NodeProgress
        activeNode={stream.activeNode}
        activeNodes={stream.activeNodes}
        completedNodes={stream.completedNodes}
      />

      {/* Executive Summary Card */}
      <SummaryCard
        summary={review.summary}
        summaryMarkdown={review.summary_markdown}
        riskScore={review.risk_score}
      />

      {/* Workspace Tabs & Filter Toolbar */}
      <div className="space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pt-2">
          <Tabs
            items={[
              { id: "findings", label: "Findings", count: allFindings.length },
              { id: "diff", label: "Unified Diff View" },
            ]}
            activeTab={activeTab}
            onChange={(tab) => setActiveTab(tab as "findings" | "diff")}
          />

          {/* Filter Toolbar for Findings */}
          {activeTab === "findings" && (
            <div className="flex flex-wrap items-center gap-2">
              <Input
                placeholder="Search findings..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                className="w-48 sm:w-56 text-xs h-9 min-h-[36px]"
              />

              {/* Severity Dropdown */}
              <select
                aria-label="Filter by Severity"
                value={severityFilter}
                onChange={(e) =>
                  setSeverityFilter(e.target.value as Severity | "all")
                }
                className="bg-slate-900 border border-slate-700 text-slate-200 text-xs rounded-lg px-2.5 py-1.5 min-h-[36px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500"
              >
                <option value="all">All Severities</option>
                <option value="critical">Critical</option>
                <option value="high">High</option>
                <option value="medium">Medium</option>
                <option value="low">Low</option>
                <option value="info">Info</option>
              </select>

              {/* Category Dropdown */}
              <select
                aria-label="Filter by Category"
                value={categoryFilter}
                onChange={(e) =>
                  setCategoryFilter(e.target.value as FindingCategory | "all")
                }
                className="bg-slate-900 border border-slate-700 text-slate-200 text-xs rounded-lg px-2.5 py-1.5 min-h-[36px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500"
              >
                <option value="all">All Categories</option>
                <option value="correctness">Correctness</option>
                <option value="security">Security</option>
                <option value="maintainability">Maintainability</option>
              </select>
            </div>
          )}
        </div>

        {/* Tab 1: Findings List */}
        {activeTab === "findings" ? (
          filteredFindings.length === 0 ? (
            <div className="bg-slate-900/40 border border-slate-800 rounded-xl p-12 text-center">
              <p className="text-sm text-slate-400">
                {allFindings.length === 0
                  ? "No findings discovered for this review session."
                  : "No findings match the active severity/category filter."}
              </p>
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-3">
              {filteredFindings.map((finding, idx) => (
                <FindingCard key={finding.id || idx} finding={finding} />
              ))}
            </div>
          )
        ) : (
          /* Tab 2: Unified Diff View */
          <DiffViewer findings={allFindings} />
        )}
      </div>

      {/* Human Approval Barrier Dialog */}
      <ApprovalModal
        isOpen={isApprovalModalOpen}
        onClose={() => setIsApprovalModalOpen(false)}
        review={review}
        onSuccess={() => refetch()}
      />
    </div>
  );
}

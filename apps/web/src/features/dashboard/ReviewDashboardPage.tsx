import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { api } from "../../api/client";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import {
  Card,
  CardContent,
  CardDescription,
  CardTitle,
} from "../../components/ui/Card";
import { HealthBanner } from "./HealthBanner";
import { NewReviewModal } from "./NewReviewModal";

export function ReviewDashboardPage() {
  const [isModalOpen, setIsModalOpen] = useState(false);

  const {
    data: reviews,
    isLoading,
    isError,
    refetch,
  } = useQuery({
    queryKey: ["reviews"],
    queryFn: () => api.listReviews(50),
    refetchInterval: 10000,
  });

  return (
    <div className="space-y-6 flex-1 flex flex-col">
      <HealthBanner />

      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h2 className="text-xl font-bold text-white tracking-tight">
            Review Sessions
          </h2>
          <p className="text-xs text-slate-400 mt-1">
            Track automated parallel specialist reviews, risk assessments, and
            human gate approvals.
          </p>
        </div>

        <Button variant="primary" onClick={() => setIsModalOpen(true)}>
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
              d="M12 4v16m8-8H4"
            />
          </svg>
          Start New Review
        </Button>
      </div>

      {isLoading ? (
        <div className="space-y-3 animate-pulse">
          {[1, 2, 3].map((i) => (
            <div
              key={i}
              className="h-20 bg-slate-900/60 border border-slate-800 rounded-xl"
            />
          ))}
        </div>
      ) : isError ? (
        <Card>
          <CardContent className="text-center py-8">
            <p className="text-sm text-rose-300">
              Failed to load review sessions from API.
            </p>
            <Button
              variant="secondary"
              size="sm"
              className="mt-3"
              onClick={() => refetch()}
            >
              Try Again
            </Button>
          </CardContent>
        </Card>
      ) : !reviews || reviews.length === 0 ? (
        <Card className="flex-1 flex flex-col items-center justify-center py-16 text-center border-dashed">
          <div className="h-12 w-12 rounded-full bg-slate-800/80 flex items-center justify-center text-slate-400 mb-3 border border-slate-700">
            <svg
              className="w-6 h-6"
              fill="none"
              viewBox="0 0 24 24"
              stroke="currentColor"
              strokeWidth={1.5}
              aria-hidden="true"
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z"
              />
            </svg>
          </div>
          <CardTitle className="text-base text-slate-200">
            No Code Reviews Yet
          </CardTitle>
          <CardDescription className="max-w-md mt-1 mb-5">
            Create your first automated code review session by pasting a git
            diff or ingesting a GitHub pull request.
          </CardDescription>
          <Button variant="primary" onClick={() => setIsModalOpen(true)}>
            Start First Review
          </Button>
        </Card>
      ) : (
        <div className="grid grid-cols-1 gap-3">
          {reviews.map((review) => {
            const riskVariant = (
              review.summary?.overall_risk ||
              review.risk_score ||
              "info"
            ).toLowerCase() as "critical" | "high" | "medium" | "low" | "info";
            const findingsCount = review.findings?.length ?? 0;
            const dateStr = review.created_at
              ? new Date(review.created_at).toLocaleString(undefined, {
                  dateStyle: "medium",
                  timeStyle: "short",
                })
              : "Recently";

            return (
              <Card
                key={review.id}
                className="hover:border-slate-700 transition duration-150 group"
              >
                <div className="p-5 flex flex-col md:flex-row md:items-center justify-between gap-4">
                  <div className="space-y-1.5 flex-1 min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <Link
                        to={`/reviews/${review.id}`}
                        className="text-base font-semibold text-white hover:text-emerald-400 transition truncate max-w-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 rounded"
                      >
                        {review.title}
                      </Link>
                      <Badge variant={review.status}>
                        {review.status.replace("_", " ")}
                      </Badge>
                      {review.risk_score && (
                        <Badge variant={riskVariant}>
                          Risk: {review.risk_score}
                        </Badge>
                      )}
                    </div>

                    <div className="flex flex-wrap items-center gap-3 text-xs text-slate-400">
                      <span>
                        Source:{" "}
                        <strong className="text-slate-300 font-medium">
                          {review.source_type}
                        </strong>
                      </span>
                      <span>•</span>
                      <span>Created: {dateStr}</span>
                      <span>•</span>
                      <span>
                        Findings:{" "}
                        <strong className="text-slate-200 font-medium">
                          {findingsCount}
                        </strong>
                      </span>
                    </div>
                  </div>

                  <div className="flex items-center gap-3 self-end md:self-center">
                    <Link to={`/reviews/${review.id}`}>
                      <Button variant="secondary" size="sm">
                        View Workspace
                        <svg
                          className="w-3.5 h-3.5 ml-1.5 text-slate-400 group-hover:text-white transition"
                          fill="none"
                          viewBox="0 0 24 24"
                          stroke="currentColor"
                          strokeWidth={2}
                          aria-hidden="true"
                        >
                          <path
                            strokeLinecap="round"
                            strokeLinejoin="round"
                            d="M9 5l7 7-7 7"
                          />
                        </svg>
                      </Button>
                    </Link>
                  </div>
                </div>
              </Card>
            );
          })}
        </div>
      )}

      <NewReviewModal
        isOpen={isModalOpen}
        onClose={() => setIsModalOpen(false)}
      />
    </div>
  );
}

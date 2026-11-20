import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { connectReviewStream } from "./sse";
import type { Finding, ReviewStreamEvent, ReviewView } from "./types";

export interface ReviewStreamState {
  activeNode: string | null;
  activeNodes: string[];
  completedNodes: string[];
  isConnected: boolean;
  error: string | null;
  liveFindings: Finding[];
}

/**
 * Custom React hook consuming SSE events for a review and
 * dynamically synchronizing with TanStack Query.
 */
export function useReviewStream(
  reviewId: string | undefined,
): ReviewStreamState {
  const queryClient = useQueryClient();
  const [activeNode, setActiveNode] = useState<string | null>(null);
  const [activeNodes, setActiveNodes] = useState<string[]>([]);
  const [completedNodes, setCompletedNodes] = useState<string[]>([]);
  const [isConnected, setIsConnected] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [liveFindings, setLiveFindings] = useState<Finding[]>([]);

  useEffect(() => {
    if (!reviewId) return;

    const unsubscribe = connectReviewStream(reviewId, {
      onOpen: () => {
        setIsConnected(true);
        setError(null);
      },
      onClose: () => {
        setIsConnected(false);
      },
      onError: (err) => {
        setError(err.message);
      },
      onEvent: (event: ReviewStreamEvent) => {
        if (event.event === "node_start") {
          setActiveNode(event.node);
          setActiveNodes((prev) =>
            prev.includes(event.node) ? prev : [...prev, event.node],
          );
          // Mark previous nodes as completed if moving forward
          setCompletedNodes((prev) => {
            if (
              activeNode &&
              activeNode !== event.node &&
              !prev.includes(activeNode)
            ) {
              return [...prev, activeNode];
            }
            return prev;
          });
        } else if (event.event === "finding_discovered") {
          setLiveFindings((prev) => {
            const exists = prev.some(
              (f) =>
                f.dedupe_fingerprint === event.finding.dedupe_fingerprint ||
                (f.file_path === event.finding.file_path &&
                  f.line_start === event.finding.line_start &&
                  f.title === event.finding.title),
            );
            if (exists) return prev;
            return [...prev, event.finding];
          });

          // Dynamically update the cached ReviewView
          queryClient.setQueryData<ReviewView>(
            ["review", reviewId],
            (oldReview) => {
              if (!oldReview) return oldReview;
              const currentFindings = oldReview.findings ?? [];
              const exists = currentFindings.some(
                (f) =>
                  f.dedupe_fingerprint === event.finding.dedupe_fingerprint ||
                  (f.file_path === event.finding.file_path &&
                    f.line_start === event.finding.line_start &&
                    f.title === event.finding.title),
              );
              if (exists) return oldReview;
              return {
                ...oldReview,
                findings: [...currentFindings, event.finding],
              };
            },
          );
        } else if (event.event === "awaiting_approval") {
          setActiveNode("human_approval_gate");
          queryClient.setQueryData<ReviewView>(["review", reviewId], (old) => {
            if (!old) return old;
            return {
              ...old,
              status: "awaiting_approval",
              summary: event.summary as ReviewView["summary"],
            };
          });
          queryClient.invalidateQueries({ queryKey: ["review", reviewId] });
        } else if (event.event === "completed") {
          setActiveNode(null);
          setCompletedNodes((prev) =>
            prev.includes("finish")
              ? prev
              : [...prev, "human_approval_gate", "post_or_export", "finish"],
          );
          queryClient.setQueryData<ReviewView>(["review", reviewId], (old) => {
            if (!old) return old;
            return {
              ...old,
              status: "completed",
              summary: event.summary as ReviewView["summary"],
            };
          });
          queryClient.invalidateQueries({ queryKey: ["review", reviewId] });
          queryClient.invalidateQueries({ queryKey: ["reviews"] });
        } else if (event.event === "error") {
          setError(event.detail);
          setActiveNode(null);
          queryClient.invalidateQueries({ queryKey: ["review", reviewId] });
        }
      },
    });

    return () => {
      unsubscribe();
    };
  }, [reviewId, queryClient, activeNode]);

  return {
    activeNode,
    activeNodes,
    completedNodes,
    isConnected,
    error,
    liveFindings,
  };
}

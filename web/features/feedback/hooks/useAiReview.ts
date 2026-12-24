"use client";

import { useQuery } from "@tanstack/react-query";

import { type AiReview, fetchAiReview } from "@/features/feedback/api/ai-review";
import { useScope } from "@/lib/useScope";

/** Poll period while a review is pending (ADR-085 §6). */
export const AI_REVIEW_POLL_MS = 3_000;

export function aiReviewQueryKey(tenant: string, gh: string, recordId: string) {
  return ["ai-review", tenant, gh, recordId] as const;
}

/** Poll only while the review is pending; a reviewed, unknown, failed or absent review is final. */
export function aiReviewRefetchInterval(data: AiReview | null | undefined): number | false {
  return data?.status === "pending" ? AI_REVIEW_POLL_MS : false;
}

/**
 * The AI review of one episode. staleTime 0 (never trusted from cache); polls about every 3 s
 * while pending. Data is null when no review exists (404): that is the empty state, not an error.
 */
export function useAiReview(recordId: string) {
  const { tenant, gh } = useScope();
  return useQuery<AiReview | null, Error>({
    queryKey: aiReviewQueryKey(tenant, gh, recordId),
    queryFn: ({ signal }) => fetchAiReview(recordId, { tenant, gh }, signal),
    staleTime: 0,
    refetchInterval: (q) => aiReviewRefetchInterval(q.state.data),
  });
}

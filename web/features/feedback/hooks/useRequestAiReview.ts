"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";

import { type AiReview, requestAiReview } from "@/features/feedback/api/ai-review";
import { aiReviewQueryKey } from "@/features/feedback/hooks/useAiReview";
import { useScope } from "@/lib/useScope";

/**
 * Request an AI review (POST, 202). The answer (usually `pending`) replaces the cached review,
 * then the review query is invalidated so polling picks up the worker's result.
 */
export function useRequestAiReview(recordId: string) {
  const { tenant, gh } = useScope();
  const queryClient = useQueryClient();
  const key = aiReviewQueryKey(tenant, gh, recordId);
  return useMutation<AiReview, Error, void>({
    mutationFn: () => requestAiReview(recordId, { tenant, gh }),
    onSuccess: (review) => {
      queryClient.setQueryData(key, review);
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: key });
    },
  });
}

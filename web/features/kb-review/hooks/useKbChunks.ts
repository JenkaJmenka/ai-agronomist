"use client";

import { useQuery } from "@tanstack/react-query";

import {
  type FetchChunksParams,
  fetchChunks,
  type KbChunkList,
  type KbReviewError,
} from "@/features/kb-review/api/kbReview";

export const KB_CHUNKS_KEY = "kb-review-chunks";

/**
 * The review list. staleTime 0 and no retry: a reviewer must not read from
 * a cached list, and a 403 or 503 is an answer, not a transient fault.
 */
export function useKbChunks(params: FetchChunksParams) {
  return useQuery<KbChunkList, KbReviewError | Error>({
    queryKey: [
      KB_CHUNKS_KEY,
      params.tenant,
      params.status,
      params.collection,
      params.licenceStatus,
      params.limit,
      params.offset,
    ],
    queryFn: () => fetchChunks(params),
    staleTime: 0,
    retry: false,
  });
}

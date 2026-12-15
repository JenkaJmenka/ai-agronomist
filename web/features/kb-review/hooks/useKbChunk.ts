"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  fetchChunk,
  type KbChunkResponse,
  type KbDecision,
  type KbDecisionResponse,
  type KbReviewError,
  submitDecision,
} from "@/features/kb-review/api/kbReview";
import { KB_CHUNKS_KEY } from "@/features/kb-review/hooks/useKbChunks";

export const KB_CHUNK_KEY = "kb-review-chunk";

export interface DecisionRequest {
  readonly decision: KbDecision;
  /** The text_hash of the chunk response that rendered the pane. */
  readonly textHash: string;
  readonly note: string;
}

/**
 * The open chunk and its decision mutation. staleTime 0: a reviewer must not
 * sign from a cached text. No optimistic update: the list and the chunk are
 * refetched only after the server confirmed. A failed decision is never
 * retried; on a 409 text_changed the chunk is fetched again so the reviewer
 * reads the new text before deciding anything.
 */
export function useKbChunk(tenant: string, id: string) {
  const queryClient = useQueryClient();
  const chunkKey = [KB_CHUNK_KEY, tenant, id];

  const query = useQuery<KbChunkResponse, KbReviewError | Error>({
    queryKey: chunkKey,
    queryFn: () => fetchChunk({ tenant, id }),
    staleTime: 0,
    retry: false,
  });

  const mutation = useMutation<KbDecisionResponse, KbReviewError | Error, DecisionRequest>({
    mutationFn: (input) => submitDecision({ tenant, id, ...input }),
    retry: false,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: [KB_CHUNKS_KEY] });
      void queryClient.invalidateQueries({ queryKey: chunkKey });
    },
    onError: (error) => {
      if ("reason" in error && error.reason === "text_changed") {
        void queryClient.invalidateQueries({ queryKey: chunkKey });
      }
    },
  });

  return { query, mutation };
}

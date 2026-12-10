"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  type EpisodeVerdictResponse,
  fetchReviewQueue,
  type ReviewQueue,
  type ReviewQueueItem,
  submitEpisodeVerdict,
  submitVerdict,
  type VerdictInput,
  type VerdictResponse,
} from "@/features/feedback/api/feedback";
import { STALE_TIME_MS } from "@/lib/query";

/** The last server answer, tagged by kind so the banner can tell them apart. */
export type LastVerdict =
  | { readonly kind: "incident"; readonly response: VerdictResponse }
  | { readonly kind: "episode"; readonly response: EpisodeVerdictResponse };

interface VerdictContext {
  readonly previous: ReviewQueue | undefined;
}

export interface ReviewQueueState {
  readonly items: ReviewQueueItem[];
  readonly openCount: number;
  readonly isLoading: boolean;
  readonly isError: boolean;
  readonly error: Error | null;
  readonly submit: (input: Omit<VerdictInput, "tenant">) => void;
  readonly isSubmitting: boolean;
  readonly submitError: Error | null;
  readonly lastVerdict: LastVerdict | null;
}

async function sendVerdict(input: VerdictInput): Promise<LastVerdict> {
  if (input.kind === "episode") {
    return { kind: "episode", response: await submitEpisodeVerdict(input) };
  }
  return { kind: "incident", response: await submitVerdict(input) };
}

/** The queue without the labelled item; kind AND id identify it (ADR-040 §2.5). */
export function removeQueueItem(
  queue: ReviewQueue | undefined,
  kind: ReviewQueueItem["kind"],
  id: string,
): ReviewQueue | undefined {
  if (!queue) return queue;
  const items = queue.items.filter((item) => !(item.kind === kind && item.id === id));
  const removed = queue.items.length - items.length;
  return { ...queue, items, open_count: Math.max(0, queue.open_count - removed) };
}

/**
 * Review queue of open incidents and upload episodes with an optimistic
 * verdict mutation (plan §7.4): the labelled item leaves the queue
 * instantly, comes back on error (rollback), and the queue + learning
 * progress reconcile with the server on settle. Incident verdicts go to
 * mark-anomaly, episode verdicts to episode-verdict (ADR-040 §2.5).
 */
export function useReviewQueue(tenant: string, gh: string): ReviewQueueState {
  const queryClient = useQueryClient();
  const queueKey = ["review-queue", tenant, gh];

  const query = useQuery<ReviewQueue, Error>({
    queryKey: queueKey,
    queryFn: () => fetchReviewQueue({ tenant, gh }),
    staleTime: STALE_TIME_MS.incidents,
  });

  const mutation = useMutation<LastVerdict, Error, Omit<VerdictInput, "tenant">, VerdictContext>({
    mutationFn: (input) => sendVerdict({ ...input, tenant }),
    onMutate: async (input) => {
      await queryClient.cancelQueries({ queryKey: queueKey });
      const previous = queryClient.getQueryData<ReviewQueue>(queueKey);
      queryClient.setQueryData<ReviewQueue | undefined>(queueKey, (current) =>
        removeQueueItem(current, input.kind, input.itemId),
      );
      return { previous };
    },
    onError: (_error, _input, context) => {
      if (context?.previous) {
        queryClient.setQueryData(queueKey, context.previous);
      }
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: queueKey });
      void queryClient.invalidateQueries({ queryKey: ["learning-progress", tenant] });
    },
  });

  return {
    items: query.data?.items ?? [],
    openCount: query.data?.open_count ?? 0,
    isLoading: query.isPending,
    isError: query.isError,
    error: query.error,
    submit: (input) => mutation.mutate(input),
    isSubmitting: mutation.isPending,
    submitError: mutation.error,
    lastVerdict: mutation.data ?? null,
  };
}

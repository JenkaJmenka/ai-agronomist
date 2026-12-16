"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";

import {
  type EpisodeSpan,
  type EpisodeSpansResult,
  fetchEpisodeSpans,
} from "@/features/anomalies/api/episodeSpans";
import { STALE_TIME_MS } from "@/lib/query";
import { useScope } from "@/lib/useScope";

export interface EpisodeSpansState {
  readonly spans: EpisodeSpan[];
  /** The server cut at least one source; counts cover only the returned spans. */
  readonly truncated: boolean;
  readonly isLoading: boolean;
  /** Window/threshold changed; stale spans stay on screen while loading. */
  readonly isRefetching: boolean;
  readonly isError: boolean;
  readonly error: Error | null;
}

/** Episode spans of the current window (ADR-077 D1), aggregated in the client. */
export function useEpisodeSpans(params: {
  windowStart: string | null;
  windowEnd: string | null;
  threshold: number;
  enabled: boolean;
}): EpisodeSpansState {
  const { tenant, gh } = useScope();
  const { windowStart, windowEnd, threshold, enabled } = params;

  const query = useQuery<EpisodeSpansResult, Error>({
    queryKey: ["episode-spans", tenant, gh, windowStart, windowEnd, threshold],
    queryFn: ({ signal }) =>
      fetchEpisodeSpans({
        tenant,
        gh,
        start: windowStart ?? "",
        end: windowEnd ?? "",
        threshold,
        signal,
      }),
    enabled: enabled && windowStart !== null && windowEnd !== null,
    staleTime: STALE_TIME_MS.anomaliesInWindow,
    placeholderData: keepPreviousData,
    retry: 1,
  });

  return {
    spans: query.data?.spans ?? [],
    truncated: query.data?.truncated ?? false,
    isLoading: query.isPending && query.isFetching,
    isRefetching: query.isFetching && !query.isPending,
    isError: query.isError,
    error: query.error,
  };
}

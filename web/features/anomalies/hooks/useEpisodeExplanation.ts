"use client";

import { useQuery } from "@tanstack/react-query";

import {
  type EpisodeExplanation,
  fetchEpisodeExplanation,
} from "@/features/anomalies/api/explanation";
import { useScope } from "@/lib/useScope";

/**
 * Detail of one explanation. staleTime 0: a pending row must show as soon as it lands;
 * while the status is pending it polls every 10 s. Data is null when none is stored (404).
 */
export function useEpisodeExplanation(recordId: string) {
  const { tenant, gh } = useScope();
  return useQuery<EpisodeExplanation | null, Error>({
    queryKey: ["episode-explanation", tenant, gh, recordId],
    queryFn: ({ signal }) => fetchEpisodeExplanation(recordId, { tenant, gh }, signal),
    staleTime: 0,
    refetchInterval: (q) => (q.state.data?.status === "pending" ? 10_000 : false),
  });
}

"use client";

import { useQuery } from "@tanstack/react-query";

import {
  type EpisodeExplanation,
  fetchEpisodeExplanation,
} from "@/features/anomalies/api/explanation";

/** Detail of one explanation. staleTime 0: a pending row must show as soon as it lands. */
export function useEpisodeExplanation(recordId: string) {
  return useQuery<EpisodeExplanation, Error>({
    queryKey: ["episode-explanation", recordId],
    queryFn: ({ signal }) => fetchEpisodeExplanation(recordId, signal),
    staleTime: 0,
  });
}

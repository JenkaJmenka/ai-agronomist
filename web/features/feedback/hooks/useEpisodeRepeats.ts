"use client";

import { useQuery } from "@tanstack/react-query";

import { type EpisodeRepeats, fetchEpisodeRepeats } from "@/features/feedback/api/ai-review";
import { useScope } from "@/lib/useScope";

export function episodeRepeatsQueryKey(tenant: string, gh: string, recordId: string) {
  return ["episode-repeats", tenant, gh, recordId] as const;
}

/**
 * The repeat facts of one episode (ADR-085 §3.1). staleTime 0: the counts change as episodes
 * arrive and the endpoint is deliberately not cached. Data is null when the episode is unknown (404).
 */
export function useEpisodeRepeats(recordId: string) {
  const { tenant, gh } = useScope();
  return useQuery<EpisodeRepeats | null, Error>({
    queryKey: episodeRepeatsQueryKey(tenant, gh, recordId),
    queryFn: ({ signal }) => fetchEpisodeRepeats(recordId, { tenant, gh }, signal),
    staleTime: 0,
  });
}

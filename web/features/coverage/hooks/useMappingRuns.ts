"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  type DecideProposalInput,
  decideProposal,
  fetchMappingRuns,
  type MappingProposal,
  type MappingRun,
  type MappingRunsResponse,
  type StartMappingRunInput,
  startMappingRun,
} from "@/features/coverage/api/mapping";
import { channelsQueryKey } from "@/features/coverage/hooks/useCoverage";

/** Poll interval while the newest run is pending (ADR-041 §5.1 step 4). */
export const MAPPING_POLL_MS = 5_000;

export function mappingRunsQueryKey(tenant: string, gh: string) {
  return ["coverage", "mapping-runs", tenant, gh] as const;
}

/** Polls every 5 s while the newest run is pending, never otherwise. */
export function mappingRefetchInterval(data: MappingRunsResponse | undefined): number | false {
  return data?.runs[0]?.status === "pending" ? MAPPING_POLL_MS : false;
}

/** Runs are never cached by the API either: an operator waits on a pending run. */
export function useMappingRuns(tenant: string, gh: string) {
  return useQuery<MappingRunsResponse, Error>({
    queryKey: mappingRunsQueryKey(tenant, gh),
    queryFn: () => fetchMappingRuns({ tenant, gh }),
    staleTime: 0,
    refetchInterval: (query) => mappingRefetchInterval(query.state.data),
  });
}

export function useStartMappingRun(tenant: string, gh: string) {
  const queryClient = useQueryClient();
  return useMutation<MappingRun, Error, StartMappingRunInput>({
    mutationFn: startMappingRun,
    onSettled: () => queryClient.invalidateQueries({ queryKey: mappingRunsQueryKey(tenant, gh) }),
  });
}

/** Confirm or reject; a confirm also refetches the channel list (the role changed). */
export function useDecideProposal(tenant: string, gh: string) {
  const queryClient = useQueryClient();
  return useMutation<MappingProposal, Error, DecideProposalInput>({
    mutationFn: decideProposal,
    onSuccess: (_saved, input) => {
      void queryClient.invalidateQueries({ queryKey: mappingRunsQueryKey(tenant, gh) });
      if (input.decision === "confirm") {
        void queryClient.invalidateQueries({ queryKey: channelsQueryKey(tenant, gh) });
      }
    },
  });
}

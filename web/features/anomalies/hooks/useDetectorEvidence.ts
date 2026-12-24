"use client";

import { useQuery } from "@tanstack/react-query";

import {
  type DetectorEvidence,
  fetchDetectorEvidence,
} from "@/features/anomalies/api/detectorEvidence";
import { useScope } from "@/lib/useScope";

export function detectorEvidenceQueryKey(tenant: string, gh: string, recordId: string | null) {
  return ["detector-evidence", tenant, gh, recordId] as const;
}

/**
 * The stored site detector evidence of one episode (ADR-099 D3). staleTime 0: the endpoint is
 * deliberately not cached and an ongoing episode's evidence changes. Data is null on a 404.
 */
export function useDetectorEvidence(recordId: string | null) {
  const { tenant, gh } = useScope();
  return useQuery<DetectorEvidence | null, Error>({
    queryKey: detectorEvidenceQueryKey(tenant, gh, recordId),
    queryFn: ({ signal }) =>
      recordId ? fetchDetectorEvidence(recordId, { tenant, gh }, signal) : Promise.resolve(null),
    enabled: Boolean(recordId),
    staleTime: 0,
  });
}

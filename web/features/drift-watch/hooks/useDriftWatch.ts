"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  type DriftSeries,
  type DriftWatchClearInput,
  type DriftWatchEpisode,
  type DriftWatchFeedbackInput,
  type DriftWatchInput,
  deleteDriftWatchFeedback,
  fetchDriftWatchEpisodes,
  fetchDriftWatchInputs,
  fetchDriftWatchSeries,
  fetchDriftWatchSeriesRange,
  postDriftWatchFeedback,
} from "@/features/drift-watch/api/driftWatch";
import type { ChartWindow } from "@/features/drift-watch/lib/driftChartWindow";
import { STALE_TIME_MS } from "@/lib/query";

/** Drift watch inputs (monitor specs) for the current tenant/greenhouse. */
export function useDriftWatchInputs(tenant: string, gh: string) {
  const query = useQuery<DriftWatchInput[], Error>({
    queryKey: ["drift-watch", "inputs", tenant, gh],
    queryFn: () => fetchDriftWatchInputs({ tenant, gh }),
    staleTime: STALE_TIME_MS.anomaliesInWindow,
  });

  return {
    inputs: query.data ?? [],
    isLoading: query.isPending,
    isError: query.isError,
    error: query.error,
  };
}

/** Drift watch episodes (newest first) for the current tenant/greenhouse. */
export function useDriftWatchEpisodes(tenant: string, gh: string) {
  const query = useQuery<DriftWatchEpisode[], Error>({
    queryKey: ["drift-watch", "episodes", tenant, gh],
    queryFn: () => fetchDriftWatchEpisodes({ tenant, gh }),
    staleTime: STALE_TIME_MS.anomaliesInWindow,
  });

  return {
    episodes: query.data ?? [],
    isLoading: query.isPending,
    isError: query.isError,
    error: query.error,
  };
}

/**
 * Label an episode. No optimistic state: the label shown is always what the
 * server returned on the refetch. The mutation stays pending until the
 * refetch settles, so the buttons cannot be pressed against stale data.
 */
export function useDriftWatchFeedback() {
  const queryClient = useQueryClient();
  return useMutation<void, Error, DriftWatchFeedbackInput>({
    mutationFn: postDriftWatchFeedback,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["drift-watch"] }),
  });
}

/**
 * Clear an episode label. The ["drift-watch"] prefix covers episodes, inputs
 * (the server re-evaluates the alert gate after a label change) and series.
 */
export function useDriftWatchClearLabel() {
  const queryClient = useQueryClient();
  return useMutation<void, Error, DriftWatchClearInput>({
    mutationFn: deleteDriftWatchFeedback,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["drift-watch"] }),
  });
}

/**
 * Replayed drift series for one input. Lazy: nothing is fetched until
 * `enabled`. Shares the ["drift-watch"] prefix, so a feedback mutation
 * refetches an open chart and its band colours follow the new label.
 */
export function useDriftWatchSeries(
  tenant: string,
  gh: string,
  inputId: string,
  weeks: number,
  enabled: boolean,
  focusTs: string | null = null,
) {
  return useQuery<DriftSeries, Error>({
    queryKey: ["drift-watch", "series", tenant, gh, inputId, weeks, focusTs],
    queryFn: () => fetchDriftWatchSeries({ tenant, gh, inputId, weeks, focusTs }),
    staleTime: STALE_TIME_MS.anomaliesInWindow,
    enabled,
  });
}

/**
 * Replayed drift series for one input over an explicit range: one request with start and end
 * (ADR-117 L1). Its key sits under ["drift-watch", "series", tenant, gh, inputId], so a feedback
 * mutation refetches it as well. Nothing is fetched while `range` is null or `enabled` is false.
 */
export function useDriftWatchSeriesRange(
  tenant: string,
  gh: string,
  inputId: string,
  range: ChartWindow | null,
  enabled: boolean,
) {
  const startMs = range?.fromMs ?? Number.NaN;
  const endMs = range?.toMs ?? Number.NaN;
  return useQuery<DriftSeries, Error>({
    queryKey: ["drift-watch", "series", tenant, gh, inputId, "range", startMs, endMs],
    queryFn: () => fetchDriftWatchSeriesRange({ tenant, gh, inputId, startMs, endMs }),
    staleTime: STALE_TIME_MS.anomaliesInWindow,
    enabled: enabled && range !== null,
  });
}

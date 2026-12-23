"use client";

import { useQuery } from "@tanstack/react-query";

import {
  type DetectorSeries,
  fetchDetectorSeries,
} from "@/features/anomalies/api/detectorEvidence";
import { STALE_TIME_MS } from "@/lib/query";
import { useScope } from "@/lib/useScope";

function isoOrNull(value: Date | null): string | null {
  return value !== null && Number.isFinite(value.getTime()) ? value.toISOString() : null;
}

/**
 * The difference series of one episode over the page window (ADR-099 D5). `start` and `end` are
 * sent only when both dates exist, so the chart lines up with the raw channels above it. While a
 * new window of the same episode loads, the previous series stays on screen; another episode
 * never shows the previous one's series. Data is null on a 404.
 */
export function useDetectorSeries(
  recordId: string | null,
  from: Date | null,
  to: Date | null,
  enabled: boolean,
) {
  const { tenant, gh } = useScope();
  const fromIso = isoOrNull(from);
  const toIso = isoOrNull(to);
  const bothDates = fromIso !== null && toIso !== null;
  return useQuery<DetectorSeries | null, Error>({
    queryKey: ["detector-series", tenant, gh, recordId, fromIso, toIso] as const,
    queryFn: ({ signal }) =>
      recordId
        ? fetchDetectorSeries(
            recordId,
            {
              tenant,
              gh,
              start: bothDates ? fromIso : null,
              end: bothDates ? toIso : null,
            },
            signal,
          )
        : Promise.resolve(null),
    enabled: enabled && Boolean(recordId),
    staleTime: STALE_TIME_MS.windowedReadings,
    placeholderData: (previous, previousQuery) =>
      previousQuery?.queryKey[1] === tenant &&
      previousQuery.queryKey[2] === gh &&
      previousQuery.queryKey[3] === recordId
        ? previous
        : undefined,
  });
}

"use client";

import { useState } from "react";

import type { DriftWatchEpisode } from "@/features/drift-watch/api/driftWatch";
import { useDriftChartWindow } from "@/features/drift-watch/hooks/useDriftChartWindow";
import {
  useDriftWatchSeries,
  useDriftWatchSeriesRange,
} from "@/features/drift-watch/hooks/useDriftWatch";
import {
  coversWindow,
  episodeFocusMs,
  requestHours,
  yearBounds,
} from "@/features/drift-watch/lib/driftChartSource";
import type { ChartWindow } from "@/features/drift-watch/lib/driftChartWindow";

/** Weeks of the table sparkline's series: the page's first paint shares its query (L1). */
const TAIL_WEEKS = 13;

const parseMs = (iso: string | null | undefined): number | null => {
  const ms = iso ? Date.parse(iso) : Number.NaN;
  return Number.isFinite(ms) ? ms : null;
};

/** The year's bounds of one visit: tenant, greenhouse, input and episode (ADR-117 L1a). */
interface VisitBounds {
  readonly visit: string;
  readonly bounds: ChartWindow;
}

/**
 * The drift chart page's three series queries (ADR-117 section 7, L1-L3):
 *
 * - tail: the last 13 weeks, the table sparkline's query and key (cache shared);
 * - windowed: the URL window alone in whole hours rounded outward (L1b), only while the tail
 *   does not cover it and the year is not loaded; it follows the URL, never a drag preview;
 * - year: 52 weeks ending at the window_end of the visit's first tail (never the browser clock),
 *   fixed for the visit (L1a), started only after the series of the first paint has settled, so
 *   it never queues ahead of it.
 */
export function useDriftChartSeries(
  tenant: string,
  gh: string,
  inputId: string,
  enabled: boolean,
  episode: DriftWatchEpisode | null,
) {
  const tail = useDriftWatchSeries(tenant, gh, inputId, TAIL_WEEKS, enabled, null);
  const tailData = tail.data && !tail.data.reason ? tail.data : null;
  const anchorMs = parseMs(tailData?.window_end);
  const detectedMs = parseMs(episode?.first_detected_ts);

  // The year's bounds come from the visit's first tail and stay while the visit does (L1a): a
  // refetched tail with a newer window_end moves the numbers, not the year or its query key.
  const visit = [tenant, gh, inputId, episode?.first_detected_ts ?? ""].join("/");
  const [held, setHeld] = useState<VisitBounds | null>(null);
  const heldBounds = held !== null && held.visit === visit ? held.bounds : null;
  const bounds = heldBounds ?? (anchorMs === null ? null : yearBounds(anchorMs, detectedMs));
  // Set state during render: https://react.dev/reference/react/useState#storing-information-from-previous-renders
  if (heldBounds === null && bounds !== null) {
    setHeld({ visit, bounds });
  }
  const { window: urlWindow } = useDriftChartWindow(bounds, episodeFocusMs(episode));
  const tailCovers = urlWindow !== null && coversWindow(tailData, urlWindow);

  const yearKey = bounds ? `${tenant}/${gh}/${inputId}/${bounds.fromMs}/${bounds.toMs}` : null;
  const [yearStartedFor, setYearStartedFor] = useState<string | null>(null);
  const yearStarted = yearKey !== null && yearStartedFor === yearKey;

  const year = useDriftWatchSeriesRange(tenant, gh, inputId, bounds, enabled && yearStarted);
  const windowRange = urlWindow ? requestHours(urlWindow) : null;
  const windowed = useDriftWatchSeriesRange(
    tenant,
    gh,
    inputId,
    windowRange,
    enabled && tailData !== null && !tailCovers && !year.data,
  );

  // The year waits for the first paint: the tail when it covers the window, else the first
  // windowed request, success or error. Once started it stays started for these bounds.
  const firstPaintSettled = tailCovers || windowed.isSuccess || windowed.isError;
  // Set state during render: https://react.dev/reference/react/useState#storing-information-from-previous-renders
  if (yearKey !== null && !yearStarted && tailData !== null && firstPaintSettled) {
    setYearStartedFor(yearKey);
  }

  return { tail, windowed, year, yearBounds: bounds };
}

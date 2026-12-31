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
  yearBounds,
} from "@/features/drift-watch/lib/driftChartSource";
import { type ChartWindow, toIsoHour } from "@/features/drift-watch/lib/driftChartWindow";

/** Weeks of the table sparkline's series: the page's first paint shares its query (L1). */
const TAIL_WEEKS = 13;

const parseMs = (iso: string | null | undefined): number | null => {
  const ms = iso ? Date.parse(iso) : Number.NaN;
  return Number.isFinite(ms) ? ms : null;
};

/** The window in whole hours, as the URL writes it. */
const wholeHours = (win: ChartWindow): ChartWindow => ({
  fromMs: Date.parse(toIsoHour(win.fromMs)),
  toMs: Date.parse(toIsoHour(win.toMs)),
});

/**
 * The drift chart page's three series queries (ADR-117 section 7, L1-L3):
 *
 * - tail: the last 13 weeks, the table sparkline's query and key (cache shared);
 * - windowed: the URL window alone, only while the tail does not cover it and the year is not
 *   loaded; it follows the URL, never a drag preview;
 * - year: 52 weeks ending at the tail's window_end (never the browser clock), started only
 *   after the series of the first paint has settled, so it never queues ahead of it.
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
  const bounds = anchorMs === null ? null : yearBounds(anchorMs, detectedMs);
  const { window: urlWindow } = useDriftChartWindow(bounds, episodeFocusMs(episode));
  const tailCovers = urlWindow !== null && coversWindow(tailData, urlWindow);

  const yearKey = bounds ? `${tenant}/${gh}/${inputId}/${bounds.fromMs}/${bounds.toMs}` : null;
  const [yearStartedFor, setYearStartedFor] = useState<string | null>(null);
  const yearStarted = yearKey !== null && yearStartedFor === yearKey;

  const year = useDriftWatchSeriesRange(tenant, gh, inputId, bounds, enabled && yearStarted);
  const windowRange = urlWindow ? wholeHours(urlWindow) : null;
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
  if (yearKey !== null && !yearStarted && tailData !== null && firstPaintSettled) {
    setYearStartedFor(yearKey);
  }

  return { tail, windowed, year, yearBounds: bounds };
}

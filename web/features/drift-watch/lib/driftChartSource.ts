/**
 * Which loaded series draws which part of the drift chart page (ADR-117 section 7, L1-L3).
 *
 * Pure functions: no React, no fetch, no clock. The page loads up to three series of one input:
 * the last 13 weeks ("tail", the table sparkline's series), the selected window alone ("window",
 * only when the tail does not cover it) and the year ("year", 52 weeks ending at the anchor).
 * One series draws one picture; two are never mixed (L2).
 */

import {
  type DriftSeries,
  type DriftWatchEpisode,
  seriesWindow,
} from "@/features/drift-watch/api/driftWatch";
import { type ChartWindow, HOUR_MS } from "@/features/drift-watch/lib/driftChartWindow";
import type { DriftSpan } from "@/features/drift-watch/lib/driftHeadline";

/** Weeks of the year the page loads (ADR-117 D3). */
export const YEAR_WEEKS = 52;

export type ChartSourceName = "tail" | "window" | "year";

export interface ChartSource {
  readonly name: ChartSourceName;
  readonly series: DriftSeries;
}

type MaybeSeries = DriftSeries | null | undefined;

/**
 * The episode's start that places the default window: its onset estimate, else its first
 * detection; null without an episode or when it does not parse.
 */
export function episodeFocusMs(
  episode: Pick<DriftWatchEpisode, "onset_estimate_ts" | "first_detected_ts"> | null,
): number | null {
  if (!episode) return null;
  const ms = Date.parse(episode.onset_estimate_ts ?? episode.first_detected_ts);
  return Number.isFinite(ms) ? ms : null;
}

/**
 * The year the page asks for: 52 weeks ending at `anchorEndMs` (the server's window_end of the
 * last 13 weeks), shifted to hold an older `focusMs` exactly as `seriesWindow` does.
 */
export function yearBounds(anchorEndMs: number, focusMs: number | null): ChartWindow {
  const win = seriesWindow(anchorEndMs, YEAR_WEEKS, focusMs);
  // 52 weeks is never the server default, so seriesWindow always returns a range here.
  const startMs = win?.startMs ?? anchorEndMs;
  const endMs = win?.endMs ?? anchorEndMs;
  return { fromMs: startMs, toMs: endMs };
}

/**
 * The whole hours the window's own request asks for (ADR-117 L1b): the start rounded down, the
 * end rounded up, so the series the server returns for them holds the window. An edge already
 * on a whole hour does not move.
 */
export function requestHours(win: ChartWindow): ChartWindow {
  return {
    fromMs: Math.floor(win.fromMs / HOUR_MS) * HOUR_MS,
    toMs: Math.ceil(win.toMs / HOUR_MS) * HOUR_MS,
  };
}

/** True when the series has no reason and its own start..end holds the whole window. */
export function coversWindow(series: MaybeSeries, win: ChartWindow): boolean {
  if (!series || series.reason) return false;
  const startMs = Date.parse(series.window_start);
  const endMs = Date.parse(series.window_end);
  return startMs <= win.fromMs && win.toMs <= endMs;
}

/**
 * The series that draws the main chart and the score strip for `win`: the tail when it covers
 * the window, else the loaded year when it covers it, else the window's own series; null while
 * none covers it.
 */
export function chartSource(
  win: ChartWindow,
  loaded: {
    readonly tail: MaybeSeries;
    readonly windowed: MaybeSeries;
    readonly year: MaybeSeries;
  },
): ChartSource | null {
  if (loaded.tail && coversWindow(loaded.tail, win)) return { name: "tail", series: loaded.tail };
  if (loaded.year && coversWindow(loaded.year, win)) return { name: "year", series: loaded.year };
  if (loaded.windowed && coversWindow(loaded.windowed, win)) {
    return { name: "window", series: loaded.windowed };
  }
  return null;
}

/**
 * The series the speed is fitted on: the tail when the episode starts inside it, else the
 * loaded year; null while neither applies (no span, or the year has not arrived).
 */
export function speedSeries(
  span: DriftSpan | null,
  tail: MaybeSeries,
  year: MaybeSeries,
): DriftSeries | null {
  if (span !== null && tail && span.startMs >= Date.parse(tail.window_start)) return tail;
  return year ?? null;
}

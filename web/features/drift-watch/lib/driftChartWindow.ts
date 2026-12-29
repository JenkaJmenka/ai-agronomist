/**
 * The visible window of the Drift Watch chart page inside its year (ADR-117 D2, D4, A1, A2).
 *
 * Pure functions: no React, no DOM, no clock. "The year" is the series' own span (the 52 weeks
 * ending at the input's last processed timestamp), always passed in by the caller.
 */

export interface ChartWindow {
  /** Inclusive start, epoch milliseconds. */
  readonly fromMs: number;
  /** End, epoch milliseconds; always after `fromMs`. */
  readonly toMs: number;
}

export const HOUR_MS = 3_600_000;
export const DAY_MS = 24 * HOUR_MS;
/** Smallest window the user can choose. */
export const MIN_WINDOW_MS = 7 * DAY_MS;
/** Window shown when the URL has none: 3 weeks (ADR-117 A1). */
export const DEFAULT_WINDOW_MS = 21 * DAY_MS;
/** The default window starts this long before the episode's start (ADR-117 A1). */
export const DEFAULT_LEAD_MS = 3 * DAY_MS;
/** Widest window drawn from the raw readings; a wider one draws the 24 h mean (ADR-117 A2). */
export const RAW_MAX_WINDOW_MS = 21 * DAY_MS;
/** Query keys of the window in the chart page URL. */
export const CHART_WINDOW_KEYS = { from: "chartFrom", to: "chartTo" } as const;

const clamp = (value: number, lo: number, hi: number): number => Math.min(hi, Math.max(lo, value));

const spanOf = (win: ChartWindow): number => win.toMs - win.fromMs;

/** The smallest span allowed inside `year`: 7 days, or the whole year when it is shorter. */
const minSpan = (year: ChartWindow): number => Math.min(MIN_WINDOW_MS, spanOf(year));

/** A window from two ISO strings, or null unless both parse and `to` is after `from`. */
export function parseWindow(
  fromIso: string | null | undefined,
  toIso: string | null | undefined,
): ChartWindow | null {
  if (!fromIso || !toIso) return null;
  const fromMs = Date.parse(fromIso);
  const toMs = Date.parse(toIso);
  if (!Number.isFinite(fromMs) || !Number.isFinite(toMs) || !(toMs > fromMs)) return null;
  return { fromMs, toMs };
}

/**
 * Limit the span to MIN_WINDOW_MS .. the year's span (a year shorter than 7 days gives the
 * year), then shift the window inside the year keeping that span.
 */
export function clampWindow(win: ChartWindow, year: ChartWindow): ChartWindow {
  const yearSpan = spanOf(year);
  const span = clamp(spanOf(win), minSpan(year), yearSpan);
  const fromMs = clamp(win.fromMs, year.fromMs, year.toMs - span);
  return { fromMs, toMs: fromMs + span };
}

/**
 * The window shown when the URL has none (ADR-117 A1): with a finite `focusMs` (the episode's
 * start) DEFAULT_WINDOW_MS starting DEFAULT_LEAD_MS before it; without one the last
 * DEFAULT_WINDOW_MS of the year. Clamped to the year.
 */
export function defaultWindow(year: ChartWindow, focusMs: number | null | undefined): ChartWindow {
  if (typeof focusMs === "number" && Number.isFinite(focusMs)) {
    const fromMs = focusMs - DEFAULT_LEAD_MS;
    return clampWindow({ fromMs, toMs: fromMs + DEFAULT_WINDOW_MS }, year);
  }
  return clampWindow({ fromMs: year.toMs - DEFAULT_WINDOW_MS, toMs: year.toMs }, year);
}

export type ChartResolution = "raw" | "mean24h";

/** "raw" for a window of at most RAW_MAX_WINDOW_MS, else "mean24h" (ADR-117 A2). */
export function chartResolution(win: ChartWindow): ChartResolution {
  return spanOf(win) <= RAW_MAX_WINDOW_MS ? "raw" : "mean24h";
}

/** The URL's window clamped to the year when it parses and overlaps the year, else the default. */
export function resolveWindow(
  fromIso: string | null | undefined,
  toIso: string | null | undefined,
  year: ChartWindow,
  focusMs: number | null | undefined,
): ChartWindow {
  const parsed = parseWindow(fromIso, toIso);
  if (parsed && parsed.fromMs < year.toMs && parsed.toMs > year.fromMs) {
    return clampWindow(parsed, year);
  }
  return defaultWindow(year, focusMs);
}

/** Shift the window by `deltaMs` keeping its span; it stops at the year's edges. */
export function moveWindow(win: ChartWindow, deltaMs: number, year: ChartWindow): ChartWindow {
  return clampWindow({ fromMs: win.fromMs + deltaMs, toMs: win.toMs + deltaMs }, year);
}

/**
 * Move one edge by `deltaMs`. The edge stops where the span would fall below MIN_WINDOW_MS
 * (or the year, when shorter) and at the year's edge; the other edge never moves.
 */
export function resizeWindow(
  win: ChartWindow,
  edge: "from" | "to",
  deltaMs: number,
  year: ChartWindow,
): ChartWindow {
  const least = minSpan(year);
  if (edge === "from") {
    const fromMs = Math.min(Math.max(win.fromMs + deltaMs, year.fromMs), win.toMs - least);
    return { fromMs, toMs: win.toMs };
  }
  const toMs = Math.max(Math.min(win.toMs + deltaMs, year.toMs), win.fromMs + least);
  return { fromMs: win.fromMs, toMs };
}

/** Position of the window in the year strip as fractions 0..1. */
export function windowFractions(
  win: ChartWindow,
  year: ChartWindow,
): { left: number; width: number } {
  const yearSpan = spanOf(year);
  if (!(yearSpan > 0)) return { left: 0, width: 1 };
  const left = clamp((win.fromMs - year.fromMs) / yearSpan, 0, 1);
  const right = clamp((win.toMs - year.fromMs) / yearSpan, 0, 1);
  return { left, width: Math.max(0, right - left) };
}

/** ISO-8601 UTC of `ms` rounded to the nearest whole hour, e.g. "2026-10-01T05:00:00Z". */
export function toIsoHour(ms: number): string {
  return new Date(Math.round(ms / HOUR_MS) * HOUR_MS).toISOString().replace(".000Z", "Z");
}

/**
 * The three numbers above the Drift Watch chart (ADR-117 D9): gap now, days, speed per day.
 * Pure functions: "now" is the end of the data, never the browser clock.
 */

import type {
  DriftSeries,
  DriftSeriesPoint,
  DriftWatchEpisode,
} from "@/features/drift-watch/api/driftWatch";
import type { ChartMode } from "@/features/drift-watch/lib/driftChartData";
import { DAY_MS, HOUR_MS } from "@/features/drift-watch/lib/driftChartWindow";
import { DASH, formatDecimal } from "@/features/drift-watch/lib/driftFormat";

const finite = (value: number | null | undefined): number | null =>
  typeof value === "number" && Number.isFinite(value) ? value : null;

const mean = (values: readonly number[]): number | null =>
  values.length === 0 ? null : values.reduce((a, b) => a + b, 0) / values.length;

/** The last parseable point timestamp in epoch milliseconds, or null. */
export function dataEndMs(points: readonly DriftSeriesPoint[]): number | null {
  for (let i = points.length - 1; i >= 0; i -= 1) {
    const ms = Date.parse(points[i].ts);
    if (Number.isFinite(ms)) return ms;
  }
  return null;
}

export interface GapNow {
  readonly value: number | null;
  readonly critical: boolean;
  /** End of the data the mean was taken up to (epoch ms); null without points. */
  readonly endMs: number | null;
}

/**
 * Mean over the last 24 h up to the end of the data of (target - reference) for "paired" and of
 * dev for "deviation". Critical when the mean |dev| over the same points reaches alert_floor.
 */
export function gapNow(
  series: Pick<DriftSeries, "points" | "alert_floor">,
  mode: ChartMode,
): GapNow {
  const end = dataEndMs(series.points);
  if (end === null) return { value: null, critical: false, endMs: null };
  const recent = series.points.filter((p) => {
    const ms = Date.parse(p.ts);
    return Number.isFinite(ms) && ms > end - DAY_MS && ms <= end;
  });
  const gaps: number[] = [];
  const absDevs: number[] = [];
  for (const p of recent) {
    const dev = finite(p.dev);
    if (dev !== null) absDevs.push(Math.abs(dev));
    if (mode === "paired") {
      const target = finite(p.target);
      const reference = finite(p.reference);
      if (target !== null && reference !== null) gaps.push(target - reference);
    } else if (dev !== null) {
      gaps.push(dev);
    }
  }
  const meanAbs = mean(absDevs);
  return {
    value: mean(gaps),
    critical: meanAbs !== null && meanAbs >= series.alert_floor,
    endMs: end,
  };
}

/**
 * True when the gap, as printed (one decimal), has the sign opposite to the episode's direction
 * (ADR-117 H2): above 0 for a "-" episode, below 0 for a "+" one. False for null, for a value
 * that prints as 0.0 and without a direction.
 */
export function gapOpposesEpisode(value: number | null, direction: string | null): boolean {
  if (value === null || !Number.isFinite(value)) return false;
  const rounded = Math.round(value * 10) / 10;
  if (direction === "-") return rounded > 0;
  if (direction === "+") return rounded < 0;
  return false;
}

/**
 * True when the end of the data lies after the end of the shown chart window (ADR-118 D4), so the
 * gap belongs to a moment the chart does not show. False unless both are finite numbers.
 */
export function gapAfterWindow(
  endMs: number | null,
  windowToMs: number | null | undefined,
): boolean {
  const end = finite(endMs);
  const windowTo = finite(windowToMs);
  return end !== null && windowTo !== null && end > windowTo;
}

export interface DriftSpan {
  readonly startMs: number;
  readonly endMs: number;
  readonly ongoing: boolean;
}

/**
 * The episode's span: from its onset estimate (or first detection) to the end of the data when
 * ongoing, else to last_confirmed_ts. Null without an episode or when an end is unknown.
 */
export function driftSpan(
  episode: DriftWatchEpisode | null | undefined,
  endMs: number | null,
): DriftSpan | null {
  if (!episode) return null;
  const startMs = Date.parse(episode.onset_estimate_ts ?? episode.first_detected_ts);
  const stop = episode.ongoing ? endMs : Date.parse(episode.last_confirmed_ts);
  if (!Number.isFinite(startMs) || stop === null || !Number.isFinite(stop)) return null;
  return { startMs, endMs: stop, ongoing: episode.ongoing };
}

/** Whole days of the span (floor, never below 0); null for a null span. */
export function driftDays(span: DriftSpan | null): number | null {
  if (!span) return null;
  return Math.max(0, Math.floor((span.endMs - span.startMs) / DAY_MS));
}

const MIN_SPEED_POINTS = 24;
const MIN_SPEED_SPAN_MS = 48 * HOUR_MS;

/**
 * Least-squares slope of dev against time in days over the points inside the span. Null when
 * the finite points are fewer than 24 or span less than 48 h.
 */
export function driftSpeedPerDay(
  points: readonly DriftSeriesPoint[],
  span: DriftSpan | null,
): number | null {
  if (!span) return null;
  const xs: number[] = [];
  const ys: number[] = [];
  for (const p of points) {
    const ms = Date.parse(p.ts);
    const dev = finite(p.dev);
    if (!Number.isFinite(ms) || dev === null) continue;
    if (ms < span.startMs || ms > span.endMs) continue;
    xs.push(ms);
    ys.push(dev);
  }
  if (xs.length < MIN_SPEED_POINTS) return null;
  const first = Math.min(...xs);
  if (Math.max(...xs) - first < MIN_SPEED_SPAN_MS) return null;
  const days = xs.map((ms) => (ms - first) / DAY_MS);
  const mx = mean(days) ?? 0;
  const my = mean(ys) ?? 0;
  let num = 0;
  let den = 0;
  days.forEach((x, i) => {
    num += (x - mx) * (ys[i] - my);
    den += (x - mx) * (x - mx);
  });
  return den > 0 ? num / den : null;
}

/**
 * Signed value with its unit and one decimal, e.g. "+0.4 °C" or "-1.2". Same sign rule as
 * `signed` in driftFormat.ts (a minus below zero, else a plus) so the headline agrees with the
 * Offset column; the value is rounded first so a tiny negative never reads "-0.0".
 */
export function formatSignedValue(value: number | null, unit: string): string {
  if (value === null || !Number.isFinite(value)) return DASH;
  const rounded = Math.round(value * 10) / 10;
  const text = `${rounded < 0 ? "-" : "+"}${formatDecimal(Math.abs(rounded), 1)}`;
  const u = unit.trim();
  return u ? `${text} ${u}` : text;
}

/** Decimals for a magnitude, ADR-117 A6: 2 to 3 significant digits. Null below 0.001. */
function adaptiveDecimals(a: number): number | null {
  if (a >= 100) return 0;
  if (a >= 10) return 1;
  if (a >= 0.1) return 2;
  if (a >= 0.01) return 3;
  if (a >= 0.001) return 4;
  return null;
}

/**
 * Signed value with its unit and 2 to 3 significant digits, e.g. "+0.05 u/day", "+1.23", "+123"
 * (ADR-117 A6). Same sign and unit rule as `formatSignedValue`; trailing zeros are dropped, never
 * an exponent. Below 0.001 (and 0) it reads "0" without a sign. A value that rounding lifts into
 * the next size class (9.996 -> 10) is printed by the class of the rounded value.
 */
export function formatSignedAdaptive(value: number | null, unit: string): string {
  if (value === null || !Number.isFinite(value)) return DASH;
  const u = unit.trim();
  const withUnit = (text: string) => (u ? `${text} ${u}` : text);
  let decimals = adaptiveDecimals(Math.abs(value));
  if (decimals === null) return withUnit("0");
  let rounded = Number(formatDecimal(Math.abs(value), decimals));
  const settled = adaptiveDecimals(rounded);
  if (settled !== null && settled < decimals) {
    decimals = settled;
    rounded = Number(formatDecimal(Math.abs(value), decimals));
  }
  const digits = formatDecimal(rounded, decimals)
    .replace(/(\.\d*?)0+$/, "$1")
    .replace(/\.$/, "");
  return withUnit(`${value < 0 ? "-" : "+"}${digits}`);
}

/** "1 day", "5 days"; a dash for null. */
export function formatDayCount(days: number | null): string {
  if (days === null || !Number.isFinite(days)) return DASH;
  return `${days} ${days === 1 ? "day" : "days"}`;
}

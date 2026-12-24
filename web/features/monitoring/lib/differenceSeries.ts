/**
 * Pure helpers for the episode difference chart (ADR-099 D6). Shape only: no detector id and no
 * channel name.
 */

import type uPlot from "uplot";

import type {
  DetectorSeries,
  DetectorSeriesPoint,
} from "@/features/anomalies/api/detectorEvidence";

function toUnixSeconds(iso: string | null): number | null {
  if (iso === null) return null;
  const ms = new Date(iso).getTime();
  return Number.isFinite(ms) ? ms / 1000 : null;
}

/**
 * Points to uPlot's aligned arrays `[xs, residual, centre, lower, upper]`: x in unix seconds, a
 * null value stays null (with `spanGaps: false` it breaks the line). A point with an unparsable
 * timestamp is dropped, since uPlot needs a number on the x axis.
 */
export function toDifferenceData(points: readonly DetectorSeriesPoint[]): uPlot.AlignedData {
  const xs: number[] = [];
  const residual: (number | null)[] = [];
  const centre: (number | null)[] = [];
  const lower: (number | null)[] = [];
  const upper: (number | null)[] = [];
  for (const point of points) {
    const x = toUnixSeconds(point.ts);
    if (x === null) continue;
    xs.push(x);
    residual.push(point.residual);
    centre.push(point.centre);
    lower.push(point.lower);
    upper.push(point.upper);
  }
  return [xs, residual, centre, lower, upper];
}

/** The served window in unix seconds, or null when it is missing or empty. */
export function differenceXRange(
  series: Pick<DetectorSeries, "window_start" | "window_end">,
): [number, number] | null {
  const start = toUnixSeconds(series.window_start);
  const end = toUnixSeconds(series.window_end);
  if (start === null || end === null || end <= start) return null;
  return [start, end];
}

/**
 * A `#rgb` / `#rrggbb` token colour with an alpha, as a concrete 8-digit hex (`#rrggbbaa`) that a
 * canvas `fillStyle` parses (it does not reliably parse `color-mix()`). A colour in any other form
 * gives `transparent`, never an opaque fill over the lines.
 */
export function tokenWithAlpha(color: string, alpha: number): string {
  const match = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(color.trim());
  if (!match) return "transparent";
  const digits = match[1] ?? "";
  const six = digits.length === 3 ? digits.replace(/./g, (c) => c + c) : digits;
  const clamped = Math.min(1, Math.max(0, alpha));
  const alphaHex = Math.round(clamped * 255)
    .toString(16)
    .padStart(2, "0");
  return `#${six.toLowerCase()}${alphaHex}`;
}

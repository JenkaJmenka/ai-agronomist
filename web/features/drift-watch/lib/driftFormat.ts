/** Display formatting shared by the drift watch episode rows and the panel (ADR-088 D9). */

import type { DriftWatchEpisode, DriftWatchInput } from "@/features/drift-watch/api/driftWatch";

/**
 * Fixed-point text of `value` with a dot as the decimal separator and no grouping, e.g.
 * "1234.5" (ADR-117 H4). The one number-to-text conversion of the Drift Watch feature: it never
 * depends on the browser locale.
 */
export function formatDecimal(value: number, decimals: number): string {
  return value.toFixed(decimals);
}

/** Most decimals an axis tick prints. */
const MAX_TICK_DECIMALS = 4;

/** Decimals an axis step needs (0 for a whole step), at most MAX_TICK_DECIMALS. */
function tickDecimals(incr: number): number {
  if (!Number.isFinite(incr) || incr <= 0) return 0;
  for (let d = 0; d < MAX_TICK_DECIMALS; d += 1) {
    const scaled = incr * 10 ** d;
    if (Math.abs(scaled - Math.round(scaled)) < 1e-9 * Math.max(1, scaled)) return d;
  }
  return MAX_TICK_DECIMALS;
}

/** Drop trailing zeros after the dot ("22.50" -> "22.5", "20.0" -> "20"). */
function trimZeros(text: string): string {
  return text.includes(".") ? text.replace(/0+$/, "").replace(/\.$/, "") : text;
}

/**
 * uPlot axis `values` for the Drift Watch charts (ADR-117 H4): each tick through
 * `formatDecimal` with the decimals the increment needs and no trailing zeros, so "22.5"
 * reads the same in every browser language (uPlot's default uses Intl with the browser's).
 */
export function axisTickValues(
  _self: unknown,
  splits: readonly number[],
  _axisIdx: number,
  _foundSpace: number,
  foundIncr: number,
): string[] {
  const decimals = tickDecimals(foundIncr);
  return splits.map((v) => {
    const text = trimZeros(formatDecimal(v, decimals));
    return text === "-0" ? "0" : text;
  });
}

/**
 * Format the date of an ISO datetime (or epoch milliseconds) to "DD/MM/YY" in local time; the
 * input when it does not parse.
 */
export function formatDate(iso: string | number): string {
  const ms = typeof iso === "number" ? iso : Date.parse(iso);
  if (!Number.isFinite(ms)) return String(iso);
  return new Date(ms).toLocaleDateString(undefined, {
    day: "2-digit",
    month: "2-digit",
    year: "2-digit",
  });
}

/**
 * Format an ISO datetime (or epoch milliseconds) to "DD/MM/YY HH:MM" in local time; the input
 * when it does not parse.
 */
export function formatTs(iso: string | number): string {
  const ms = typeof iso === "number" ? iso : Date.parse(iso);
  if (!Number.isFinite(ms)) return String(iso);
  const time = new Date(ms).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  return `${formatDate(ms)} ${time}`;
}

export function signed(value: number): string {
  return `${value < 0 ? "-" : "+"}${formatDecimal(Math.abs(value), 3)}`;
}

/** Prefer the signed robust offset; else the legacy magnitude with the direction's sign. */
export function offsetText(episode: DriftWatchEpisode): string | null {
  if (episode.offset_robust != null) return signed(episode.offset_robust);
  if (episode.offset_estimate != null) {
    return `${episode.direction === "-" ? "-" : "+"}${formatDecimal(Math.abs(episode.offset_estimate), 3)}`;
  }
  return null;
}

/** Shown for a missing value. */
export const DASH = "—";

/** Calibration false-alarm rate per month, e.g. "0.55/mo". */
export function falseAlarmText(input: DriftWatchInput): string {
  return input.false_alarm_rate != null ? `${formatDecimal(input.false_alarm_rate, 2)}/mo` : DASH;
}

/** Calibration detection rate as a percentage, e.g. "91%". */
export function detectionText(input: DriftWatchInput): string {
  return input.detection_rate != null ? `${Math.round(input.detection_rate * 100)}%` : DASH;
}

/** Out-of-sample episodes against the alert budget, e.g. "2 of 3 in 13 weeks". */
export function outOfSampleText(input: DriftWatchInput): string {
  return input.oos_count != null && input.budget != null
    ? `${input.oos_count} of ${input.budget} in 13 weeks`
    : DASH;
}

/** "↑" for an upward ("+") episode, else "↓". */
export function directionArrow(direction: string): "↑" | "↓" {
  return direction === "+" ? "↑" : "↓";
}

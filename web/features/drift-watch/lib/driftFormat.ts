/** Display formatting shared by the drift watch episode rows and the panel (ADR-088 D9). */

import type { DriftWatchEpisode, DriftWatchInput } from "@/features/drift-watch/api/driftWatch";

/** Format an ISO datetime to "DD/MM/YY HH:MM" in local time. */
export function formatTs(iso: string): string {
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return iso;
  const dt = new Date(ms);
  const date = dt.toLocaleDateString(undefined, {
    day: "2-digit",
    month: "2-digit",
    year: "2-digit",
  });
  const time = dt.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  return `${date} ${time}`;
}

export function signed(value: number): string {
  return `${value < 0 ? "-" : "+"}${Math.abs(value).toFixed(3)}`;
}

/** Prefer the signed robust offset; else the legacy magnitude with the direction's sign. */
export function offsetText(episode: DriftWatchEpisode): string | null {
  if (episode.offset_robust != null) return signed(episode.offset_robust);
  if (episode.offset_estimate != null) {
    return `${episode.direction === "-" ? "-" : "+"}${Math.abs(episode.offset_estimate).toFixed(3)}`;
  }
  return null;
}

/** Shown for a missing value. */
export const DASH = "—";

/** Calibration false-alarm rate per month, e.g. "0.55/mo". */
export function falseAlarmText(input: DriftWatchInput): string {
  return input.false_alarm_rate != null ? `${input.false_alarm_rate.toFixed(2)}/mo` : DASH;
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

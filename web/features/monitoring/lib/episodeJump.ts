import type { AnomalyBand } from "@/features/monitoring/lib/anomalyBands";

/**
 * URL keys a Monitoring jump writes for a persisted episode (ADR-099 D1).
 * Deliberately not in DASHBOARD_QUERY_KEYS: sidebar navigation drops them,
 * because the band belongs to that one jump.
 */
export const EPISODE_JUMP_KEYS = ["episodeId", "episodeFrom", "episodeTo"] as const;

/** A span shorter than this is widened so it stays visible on the chart. */
const MIN_VISIBLE_SPAN_SEC = 120;
/** How far a too-short span is widened on each side. */
const SHORT_SPAN_PAD_SEC = 60;

function toUnixSeconds(value: string | null): number | null {
  if (value === null || value.trim() === "") return null;
  const ms = new Date(value).getTime();
  return Number.isFinite(ms) ? ms / 1000 : null;
}

/**
 * Episode span from the two URL values as `[startSec, endSec]` (unix seconds).
 * Null when a value is missing or unparseable, or the end is before the start.
 */
export function episodeBandFromParams(from: string | null, to: string | null): AnomalyBand | null {
  const start = toUnixSeconds(from);
  const end = toUnixSeconds(to);
  if (start === null || end === null || end < start) return null;
  if (end - start < MIN_VISIBLE_SPAN_SEC) {
    return [start - SHORT_SPAN_PAD_SEC, end + SHORT_SPAN_PAD_SEC];
  }
  return [start, end];
}

import type { AnomalyEpisode } from "@/features/anomalies/api/episodes";
import { isDriftWatchEpisode } from "@/features/anomalies/components/DriftAlertCard";

/**
 * True for an episode that is a persisted alert row with no flagged readings
 * behind it (ADR-046 D1). The backend then sends `sample_count: 0`, a 0.0
 * score and a "steady" trend as placeholders. An episode built from readings
 * always has `sample_count >= 1` (a stuck_fault episode has exactly 1).
 *
 * Decided by structure, never by a list of detector ids, so a new
 * record-backed kind is handled without a frontend change.
 */
export function hasNoSamples(episode: Pick<AnomalyEpisode, "sample_count" | "samples">): boolean {
  return episode.sample_count === 0 && episode.samples.length === 0;
}

/** A record-backed episode that is not a drift-watch alert: a site-detector check. */
export function isDetectorRecordEpisode(
  episode: Pick<AnomalyEpisode, "sample_count" | "samples" | "detector">,
): boolean {
  return hasNoSamples(episode) && !isDriftWatchEpisode(episode);
}

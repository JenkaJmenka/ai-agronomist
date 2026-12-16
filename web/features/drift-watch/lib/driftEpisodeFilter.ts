/** Filtering, ordering and filter options of the "Episodes to review" table (ADR-088 D6). */

import type { DriftWatchEpisode, DriftWatchInput } from "@/features/drift-watch/api/driftWatch";
import { kindLabel } from "@/features/drift-watch/lib/driftInputStatus";
import { episodeKey } from "@/features/drift-watch/lib/driftSeries";

export const DRIFT_SHOW_VALUES = ["all", "ongoing"] as const;
export type DriftShow = (typeof DRIFT_SHOW_VALUES)[number];

export interface DriftEpisodeFilter {
  readonly show: DriftShow;
  /** Keep only this input; null keeps every input. */
  readonly inputId: string | null;
  /** episodeKey of the open / linked episode: it passes the show filter (ADR-091 D2). Absent = null. */
  readonly linkedKey?: string | null;
}

function detectedMs(episode: DriftWatchEpisode): number {
  const ms = Date.parse(episode.first_detected_ts);
  return Number.isFinite(ms) ? ms : Number.NEGATIVE_INFINITY;
}

function isLinked(episode: DriftWatchEpisode, linkedKey: string | null): boolean {
  return (
    linkedKey != null &&
    episodeKey(episode.input_id, episode.direction, episode.first_detected_ts) === linkedKey
  );
}

/**
 * Apply the filters, then order ongoing first and newest `first_detected_ts` first (stable).
 * The linked episode passes the show filter even when ended; the input filter still applies.
 */
export function filterAndSortEpisodes(
  episodes: readonly DriftWatchEpisode[],
  { show, inputId, linkedKey = null }: DriftEpisodeFilter,
): DriftWatchEpisode[] {
  const kept = episodes.filter(
    (ep) =>
      (show !== "ongoing" || ep.ongoing || isLinked(ep, linkedKey)) &&
      (inputId == null || ep.input_id === inputId),
  );
  // Array.prototype.sort is stable, so equal keys keep their API order.
  return kept.sort((a, b) => {
    if (a.ongoing !== b.ongoing) return a.ongoing ? -1 : 1;
    const da = detectedMs(a);
    const db = detectedMs(b);
    if (da === db) return 0;
    return db > da ? 1 : -1;
  });
}

export interface InputFilterOption {
  readonly value: string;
  readonly label: string;
}

/**
 * Input filter options: the inputs in API order, then any input_id seen only
 * in episodes (labelled by its channel). When two options share a channel,
 * the inputs among them are named "<channel> (<kind label>)".
 */
export function inputFilterOptions(
  inputs: readonly DriftWatchInput[],
  episodes: readonly DriftWatchEpisode[],
): InputFilterOption[] {
  const entries: { value: string; channel: string; kind: string | null }[] = [];
  const seen = new Set<string>();
  for (const input of inputs) {
    if (seen.has(input.input_id)) continue;
    seen.add(input.input_id);
    entries.push({ value: input.input_id, channel: input.target_channel, kind: input.kind });
  }
  for (const ep of episodes) {
    if (seen.has(ep.input_id)) continue;
    seen.add(ep.input_id);
    entries.push({ value: ep.input_id, channel: ep.target_channel, kind: null });
  }
  const perChannel = new Map<string, number>();
  for (const e of entries) perChannel.set(e.channel, (perChannel.get(e.channel) ?? 0) + 1);
  return entries.map((e) => ({
    value: e.value,
    label:
      e.kind != null && (perChannel.get(e.channel) ?? 0) > 1
        ? `${e.channel} (${kindLabel(e.kind)})`
        : e.channel,
  }));
}

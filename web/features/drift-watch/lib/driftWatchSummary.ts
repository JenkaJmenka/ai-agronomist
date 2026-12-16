/** Counts behind the Drift Watch summary tiles (ADR-088 D5), computed from the loaded lists. */

import type { DriftWatchEpisode, DriftWatchInput } from "@/features/drift-watch/api/driftWatch";

export type DriftStatusBucket = "armed" | "shadow" | "uncalibrated" | "other";

export interface DriftStatusCount {
  readonly status: DriftStatusBucket;
  readonly count: number;
}

export interface DriftWatchSummary {
  readonly ongoing: number;
  readonly needReview: number;
  /** True when the episode list reached its limit, so the episode counts are not totals. */
  readonly episodesCapped: boolean;
  readonly inputsTotal: number;
  readonly inputsByStatus: readonly DriftStatusCount[];
  readonly alertsEnabled: number;
}

const NAMED_STATUSES = ["armed", "shadow", "uncalibrated"] as const;

export function summarizeDriftWatch(
  inputs: readonly DriftWatchInput[],
  episodes: readonly DriftWatchEpisode[],
  episodeLimit: number,
): DriftWatchSummary {
  const ongoing = episodes.filter((ep) => ep.ongoing === true).length;
  const needReview = episodes.filter(
    (ep) => ep.label === null || ep.label === undefined || ep.label === "",
  ).length;

  const inputsByStatus: DriftStatusCount[] = [];
  for (const status of NAMED_STATUSES) {
    const count = inputs.filter((input) => input.status === status).length;
    if (count > 0) inputsByStatus.push({ status, count });
  }
  const named: readonly string[] = NAMED_STATUSES;
  const other = inputs.filter((input) => !named.includes(input.status)).length;
  if (other > 0) inputsByStatus.push({ status: "other", count: other });

  return {
    ongoing,
    needReview,
    episodesCapped: episodes.length >= episodeLimit,
    inputsTotal: inputs.length,
    inputsByStatus,
    alertsEnabled: inputs.filter((input) => input.alert_state === "enabled").length,
  };
}

/**
 * Sort/filter config of the "Anomaly episodes" list (ADR-087 D3, D4, D6).
 *
 * Pure: no React, no DOM. The shared kit (`@/components/ui/tableView`) applies
 * it. Hard rule (ADR-077, ADR-087 D4): every detector, channel and severity
 * option is derived from the episodes of the window; this file holds no list of
 * detector ids, channel names or sensor names. The only closed set here is the
 * product's verdict vocabulary. Severity ranks come from `SEVERITY_ORDER`.
 *
 * No default sort is set: the default is the server's order (`sort: null`).
 */

import type { TableFilterDef, TableSortOption, TableViewConfig } from "@/components/ui/tableView";
import type { AnomalyEpisode } from "@/features/anomalies/api/episodes";
import { hasNoSamples } from "@/features/anomalies/lib/episodeKind";
import { detectorLabel } from "@/features/anomalies/lib/episodeOverview";
import { formatChannel } from "@/features/anomalies/lib/formatEpisode";
import { SEVERITY_ORDER, type Severity } from "@/lib/severity";

/** Verdict filter keys, in the order of the review-status bar. */
export const EPISODE_VERDICT_KEYS = ["real", "false", "unclear", "not_reviewed"] as const;
export type EpisodeVerdictKey = (typeof EPISODE_VERDICT_KEYS)[number];

/** Maps the ADR-077 verdict to its filter key; null or a missing key is "not_reviewed". */
export function episodeVerdictKey(episode: Pick<AnomalyEpisode, "verdict">): EpisodeVerdictKey {
  switch (episode.verdict) {
    case "confirmed_anomaly":
      return "real";
    case "false_positive":
      return "false";
    case "unclear":
      return "unclear";
    default:
      return "not_reviewed";
  }
}

/** The words of `ReviewStatusBar.tsx`. */
const VERDICT_LABELS: Readonly<Record<EpisodeVerdictKey, string>> = {
  real: "Real",
  false: "False",
  unclear: "Unclear",
  not_reviewed: "Not reviewed",
};

function isVerdictKey(key: string): key is EpisodeVerdictKey {
  return Object.hasOwn(VERDICT_LABELS, key);
}

/** Display label of a verdict key; an unknown key is returned as given. */
export function episodeVerdictLabel(key: string): string {
  return isVerdictKey(key) ? VERDICT_LABELS[key] : key;
}

/**
 * The text the search reads (ADR-087 D6): the headline plus the texts visible
 * on the row — channel label, detector label and the likely cause when set.
 */
export function episodeSearchText(
  episode: Pick<AnomalyEpisode, "headline" | "channel" | "detector" | "likely_cause_label">,
): string {
  const parts = [episode.headline, formatChannel(episode.channel), detectorLabel(episode.detector)];
  const cause = episode.likely_cause_label;
  if (typeof cause === "string" && cause !== "") parts.push(cause);
  return parts.join(" ");
}

function isSeverity(value: string): value is Severity {
  return Object.hasOwn(SEVERITY_ORDER, value);
}

/** Rank from `SEVERITY_ORDER`; null for a string not in it. */
function severityRank(value: string): number | null {
  return isSeverity(value) ? SEVERITY_ORDER[value] : null;
}

/** Higher rank first; strings not in `SEVERITY_ORDER` after the known ones, by name. */
function compareSeverityOptions(a: string, b: string): number {
  const rankA = severityRank(a);
  const rankB = severityRank(b);
  if (rankA !== null && rankB !== null) return rankB - rankA;
  if (rankA !== null) return -1;
  if (rankB !== null) return 1;
  return a < b ? -1 : a > b ? 1 : 0;
}

function capitalise(value: string): string {
  return value.charAt(0).toUpperCase() + value.slice(1);
}

function startMillis(episode: AnomalyEpisode): number | null {
  const ms = Date.parse(episode.start_ts);
  return Number.isNaN(ms) ? null : ms;
}

const SORT_OPTIONS: readonly TableSortOption<AnomalyEpisode>[] = [
  { key: "start", label: "Start time", value: startMillis, firstDirection: "desc" },
  {
    key: "duration",
    label: "Duration",
    value: (episode) => episode.duration_seconds,
    firstDirection: "desc",
  },
  {
    key: "peak",
    label: "Peak score",
    // A record-backed episode sends 0 as a placeholder (ADR-046): never a real score.
    value: (episode) => (hasNoSamples(episode) ? null : episode.peak_score),
    firstDirection: "desc",
  },
  {
    key: "severity",
    label: "Severity",
    value: (episode) => severityRank(episode.severity),
    firstDirection: "desc",
  },
  {
    key: "detector",
    label: "Detector",
    value: (episode) => episode.detector,
    firstDirection: "asc",
  },
  { key: "channel", label: "Channel", value: (episode) => episode.channel, firstDirection: "asc" },
];

const FILTERS: readonly TableFilterDef<AnomalyEpisode>[] = [
  {
    key: "detector",
    label: "Detector",
    allLabel: "All detectors",
    value: (episode) => episode.detector,
    optionLabel: detectorLabel,
  },
  {
    key: "severity",
    label: "Severity",
    allLabel: "All severities",
    value: (episode) => episode.severity,
    optionLabel: capitalise,
    compareOptions: compareSeverityOptions,
  },
  {
    key: "channel",
    label: "Channel",
    allLabel: "All channels",
    value: (episode) => episode.channel,
    optionLabel: formatChannel,
  },
  {
    key: "verdict",
    label: "Verdict",
    allLabel: "All verdicts",
    value: episodeVerdictKey,
    optionLabel: episodeVerdictLabel,
    fixedOptions: EPISODE_VERDICT_KEYS,
  },
];

/** The episodes list's config; a module constant, so its reference is stable. */
export const EPISODE_TABLE_VIEW: TableViewConfig<AnomalyEpisode> = {
  sortOptions: SORT_OPTIONS,
  filters: FILTERS,
  searchText: episodeSearchText,
};

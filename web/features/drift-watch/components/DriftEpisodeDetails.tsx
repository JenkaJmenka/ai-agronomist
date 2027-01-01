"use client";

import type { DriftWatchEpisode } from "@/features/drift-watch/api/driftWatch";
import { DASH, formatDecimal, formatTs, offsetText } from "@/features/drift-watch/lib/driftFormat";
import { directionWord } from "@/features/drift-watch/lib/driftSeries";

const LABEL_TEXT: Record<string, string> = {
  confirmed_drift: "Confirmed drift",
  false_alarm: "False alarm",
};

function labelText(label: string | null | undefined): string {
  if (!label) return "Not labelled";
  return LABEL_TEXT[label] ?? label;
}

/** Details of one drift episode, shown in the panel (ADR-088 D2). */
export function DriftEpisodeDetails({ episode }: { readonly episode: DriftWatchEpisode }) {
  const rows: ReadonlyArray<readonly [string, string, string?]> = [
    ["First detected", formatTs(episode.first_detected_ts)],
    ["Onset estimate", episode.onset_estimate_ts ? formatTs(episode.onset_estimate_ts) : DASH],
    ["Last confirmed", episode.last_confirmed_ts ? formatTs(episode.last_confirmed_ts) : DASH],
    ["Direction", directionWord(episode.direction)],
    ["Offset", offsetText(episode) ?? DASH],
    [
      "Peak statistic",
      episode.peak_statistic != null ? formatDecimal(episode.peak_statistic, 2) : DASH,
    ],
    ["Input status at detection", episode.input_status_at_detection || DASH],
    ["Ongoing", episode.ongoing ? "yes" : "no"],
    ["Alerting", episode.armed ? "armed" : "Shadow (informational)", "episode-alerting"],
    ["Label", labelText(episode.label)],
  ];

  return (
    <dl
      data-testid="drift-episode-details"
      className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm"
    >
      {rows.map(([term, value, testId]) => (
        <div key={term} className="contents">
          <dt className="text-text-muted">{term}</dt>
          <dd className="tabular-nums" data-testid={testId}>
            {value}
          </dd>
        </div>
      ))}
      {episode.suppressed_by ? (
        <div className="contents">
          <dt className="text-text-muted">Suppressed</dt>
          <dd data-testid="episode-suppressed-detail">suppressed (stuck sensor)</dd>
        </div>
      ) : null}
      {episode.alert_message ? (
        <div className="contents">
          <dt className="text-text-muted">Message</dt>
          <dd data-testid="episode-message">{episode.alert_message}</dd>
        </div>
      ) : null}
    </dl>
  );
}

"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { parseAsFloat, parseAsString, useQueryStates } from "nuqs";

import { Button } from "@/components/ui/Button";
import { monitoringJumpWindow } from "@/features/anomalies/lib/anomalyJumpWindow";
import { useReadingsBounds } from "@/features/monitoring/hooks/useReadingsBounds";
import { pickDashboardSearchParams } from "@/lib/dashboardQuery";
import { DEFAULT_SCORE_THRESHOLD } from "@/lib/severity";

interface MonitoringJumpLinkProps {
  readonly timestamp: string;
  /** Affected sensor channels — pre-selected in the Monitoring toggles. */
  readonly channels?: readonly string[] | null;
  /**
   * Episode this sample belongs to — when set, the jump frames the whole
   * episode span instead of a fixed pad around this one sample, so a short
   * episode does not shrink to a sliver of the chart and a long one is not
   * clipped. Omit when the sample has no episode context (e.g. Top/Grouped
   * anomalies rows).
   *
   * `record_id` is the persisted `anomaly_episodes` id. When it is set (and
   * both timestamps parse) the link also carries `episodeId`, `episodeFrom`
   * and `episodeTo`, so Monitoring paints the span (ADR-099 D1).
   */
  readonly episode?: {
    readonly start_ts: string;
    readonly end_ts: string;
    readonly record_id?: string | null;
  } | null;
}

/** ISO UTC of a timestamp, or null when it does not parse. */
function isoOrNull(value: string): string | null {
  const date = new Date(value);
  return Number.isFinite(date.getTime()) ? date.toISOString() : null;
}

/**
 * Anomaly → Monitoring jump: opens a lookback framed on the episode (or
 * centered on the sample when there is no episode context), clamped so the
 * window never extends into empty future, carries shared dashboard params,
 * and forces live off so Live rolling does not replace the jump window.
 */
export function MonitoringJumpLink({ timestamp, channels, episode }: MonitoringJumpLinkProps) {
  const search = useSearchParams();
  const [{ tenant, gh, threshold }] = useQueryStates({
    tenant: parseAsString.withDefault("tenant_1"),
    gh: parseAsString.withDefault("gh_A"),
    threshold: parseAsFloat.withDefault(DEFAULT_SCORE_THRESHOLD),
  });

  // Exports can be timestamped ahead of the clock; clamping to `now` alone
  // would slide the window off the anomaly entirely.
  const { maxTimestamp } = useReadingsBounds({ tenant, gh });
  const window = monitoringJumpWindow({ timestamp, episode }, { datasetEnd: maxTimestamp });
  const query = pickDashboardSearchParams(search);
  query.set("tenant", tenant);
  query.set("gh", gh);
  if (window) {
    query.set("from", window.from.toISOString());
    query.set("to", window.to.toISOString());
  }
  query.set("threshold", String(threshold));
  // Historical investigation — Live lookback would overwrite the jump window.
  query.set("live", "false");
  if (channels && channels.length > 0) query.set("channel", channels.join(","));
  else query.delete("channel");
  const recordId = episode?.record_id;
  const episodeFrom = episode ? isoOrNull(episode.start_ts) : null;
  const episodeTo = episode ? isoOrNull(episode.end_ts) : null;
  if (typeof recordId === "string" && recordId !== "" && episodeFrom && episodeTo) {
    query.set("episodeId", recordId);
    query.set("episodeFrom", episodeFrom);
    query.set("episodeTo", episodeTo);
  }

  return (
    <Button asChild variant="secondary" size="sm">
      <Link href={`/monitoring?${query.toString()}`} aria-label={`Open ${timestamp} in Monitoring`}>
        Monitoring →
      </Link>
    </Button>
  );
}

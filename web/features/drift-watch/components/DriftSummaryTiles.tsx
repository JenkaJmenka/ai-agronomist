"use client";

import { Skeleton } from "@/components/ui/Skeleton";
import {
  DRIFT_EPISODE_LIST_LIMIT,
  type DriftWatchEpisode,
  type DriftWatchInput,
} from "@/features/drift-watch/api/driftWatch";
import { summarizeDriftWatch } from "@/features/drift-watch/lib/driftWatchSummary";

interface DriftSummaryTilesProps {
  readonly inputs: readonly DriftWatchInput[];
  readonly episodes: readonly DriftWatchEpisode[];
  readonly isLoading: boolean;
  readonly episodeLimit?: number;
}

interface TileSpec {
  readonly testId: string;
  readonly value: number;
  readonly valueClassName: string;
  readonly caption: string;
  readonly note: string | null;
}

/** The four Drift Watch summary tiles (ADR-088 D5). */
export function DriftSummaryTiles({
  inputs,
  episodes,
  isLoading,
  episodeLimit = DRIFT_EPISODE_LIST_LIMIT,
}: DriftSummaryTilesProps) {
  const summary = summarizeDriftWatch(inputs, episodes, episodeLimit);
  const cappedNote = summary.episodesCapped ? `in the newest ${episodeLimit} episodes` : null;
  const statusText =
    summary.inputsByStatus.length === 0
      ? "none"
      : summary.inputsByStatus.map((entry) => `${entry.status} ${entry.count}`).join(" · ");

  const tiles: readonly TileSpec[] = [
    {
      testId: "drift-tile-ongoing",
      value: summary.ongoing,
      valueClassName: summary.ongoing > 0 ? "text-sev-critical" : "text-text",
      caption: "Ongoing episodes",
      note: cappedNote,
    },
    {
      testId: "drift-tile-review",
      value: summary.needReview,
      valueClassName: "text-text",
      caption: "Need review",
      note: cappedNote,
    },
    {
      testId: "drift-tile-inputs",
      value: summary.inputsTotal,
      valueClassName: "text-text",
      caption: `Inputs: ${statusText}`,
      note: null,
    },
    {
      testId: "drift-tile-alerts",
      value: summary.alertsEnabled,
      valueClassName: "text-text",
      caption: `Alerts enabled, of ${summary.inputsTotal} inputs`,
      note: null,
    },
  ];

  return (
    <div className="grid grid-cols-2 gap-4 md:grid-cols-4" data-testid="drift-summary-tiles">
      {tiles.map((tile) => (
        <div
          key={tile.testId}
          data-testid={tile.testId}
          className="rounded-[var(--radius-card)] border border-border bg-bg-elevated p-4 shadow-[var(--shadow-elevation)]"
        >
          {isLoading ? (
            <div className="space-y-2">
              <Skeleton className="h-8 w-16" />
              <Skeleton className="h-4 w-full" />
            </div>
          ) : (
            <>
              <div
                data-testid="drift-tile-value"
                className={`text-3xl font-bold tabular-nums ${tile.valueClassName}`}
              >
                {tile.value}
              </div>
              <p className="mt-1 text-sm text-text-muted">{tile.caption}</p>
              {tile.note ? <p className="text-xs text-text-muted">{tile.note}</p> : null}
            </>
          )}
        </div>
      ))}
    </div>
  );
}

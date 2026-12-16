"use client";

import type { AnomalyEpisode } from "@/features/anomalies/api/episodes";
import { DetectorEpisodeCard } from "@/features/anomalies/components/DetectorEpisodeCard";
import {
  DriftAlertCard,
  isDriftWatchEpisode,
} from "@/features/anomalies/components/DriftAlertCard";
import { EpisodeSampleRow } from "@/features/anomalies/components/EpisodeSampleRow";
import { EpisodeSummary } from "@/features/anomalies/components/EpisodeSummary";
import { isDetectorRecordEpisode } from "@/features/anomalies/lib/episodeKind";
import type { Setpoints } from "@/features/monitoring/hooks/useSetpoints";

interface EpisodeRowProps {
  readonly episode: AnomalyEpisode;
  readonly setpoints?: Setpoints;
  readonly onOpenExplanation: (recordId: string) => void;
  /** When set, the explicit "Zoom to span" control is shown. */
  readonly onZoomToSpan?: () => void;
  /** Drift Watch link for this episode; used only by a drift-watch episode. */
  readonly driftWatchHref: string;
}

/**
 * One merged anomaly episode of the episodes list: a collapsible card whose
 * summary line expands into the detector card or the raw samples the server
 * merged. Presentational; the hooks stay in `EpisodeTable`.
 */
export function EpisodeRow({
  episode,
  setpoints,
  onOpenExplanation,
  onZoomToSpan,
  driftWatchHref,
}: EpisodeRowProps) {
  return (
    <details className="rounded-[var(--radius-card)] border border-border bg-bg-elevated">
      <EpisodeSummary
        episode={episode}
        setpoints={setpoints}
        onOpenExplanation={onOpenExplanation}
        onZoomToSpan={onZoomToSpan}
      />
      {isDriftWatchEpisode(episode) ? (
        <DriftAlertCard episode={episode} href={driftWatchHref} />
      ) : null}
      {isDetectorRecordEpisode(episode) ? <DetectorEpisodeCard episode={episode} /> : null}
      {episode.samples.length > 0 ? (
        <ul className="divide-y divide-border border-t border-border">
          {episode.samples.map((sample) => (
            <EpisodeSampleRow
              key={sample.timestamp}
              sample={sample}
              fallbackChannel={episode.channel}
              episodeSpan={{ start_ts: episode.start_ts, end_ts: episode.end_ts }}
              setpoints={setpoints}
            />
          ))}
        </ul>
      ) : null}
      {episode.samples.length < episode.sample_count ? (
        <p className="px-4 py-2 text-xs text-text-muted">
          Showing the {episode.samples.length} highest-scoring of{" "}
          {episode.sample_count.toLocaleString()} samples.
        </p>
      ) : null}
    </details>
  );
}

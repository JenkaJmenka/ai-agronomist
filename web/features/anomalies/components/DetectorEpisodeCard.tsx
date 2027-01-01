import type { AnomalyEpisode } from "@/features/anomalies/api/episodes";
import { DetectorEvidence } from "@/features/anomalies/components/DetectorEvidence";
import { MonitoringJumpLink } from "@/features/anomalies/components/MonitoringJumpLink";
import {
  formatChannel,
  formatDuration,
  formatEpisodeSpan,
} from "@/features/anomalies/lib/formatEpisode";

/** Readable names for the known site-detector ids; display only, never a gate. */
const DETECTOR_NAMES: Readonly<Record<string, string>> = {
  stuck_tolerant: "Stuck sensor check (noise-tolerant)",
  pair_air_canopy: "Air vs canopy temperature check",
  pair_psychrometric: "Humidity consistency check",
  pair_redundant: "Redundant sensor check",
  activity_in_empty_house: "Activity in a greenhouse marked empty",
  setpoint_not_reached: "Air below its heating setpoint",
  pinned_at_limit: "Humidity held at its physical limit",
};

/**
 * What each check compares (ADR-046 D3). No threshold, no number, and no
 * claim about which sensor is wrong, so the copy survives a tuning change.
 */
const DETECTOR_REASONS: Readonly<Record<string, string>> = {
  stuck_tolerant:
    "The channel's readings stayed almost unchanged over this span, so the sensor may be frozen while still reporting small noise.",
  pair_air_canopy:
    "Canopy temperature and air temperature at the same location disagreed for longer than is normal for this site.",
  pair_psychrometric:
    "The measured humidity deficit did not match the value computed from air temperature and relative humidity.",
  pair_redundant: "Two sensors that measure the same quantity at the same location disagreed.",
  activity_in_empty_house:
    "Something ran in the greenhouse during a period you marked as empty: heating, a vent or screen, light, or air warming with no outside reason. The facts are listed; the cause is not known.",
  setpoint_not_reached:
    "On a day's average, the air stayed below its heating setpoint by more than in any clean week of this site. The cause is not known.",
  pinned_at_limit:
    "The humidity reading stayed at its physical limit for longer than in any clean week of this site. The humidity sensor is probably faulty.",
};

export const NEUTRAL_DETECTOR_REASON = "A per-site sensor check flagged this span.";

function detectorName(id: string): string {
  return DETECTOR_NAMES[id] ?? id.replace(/_/g, " ");
}

/**
 * Body of a site-detector episode (ADR-046 D3): an alert row with no flagged
 * readings, so there is no sample list and no score to show. Renders only
 * what the response carries; the backend headline is shown as given.
 */
export function DetectorEpisodeCard({ episode }: { readonly episode: AnomalyEpisode }) {
  const channels =
    episode.affected_sensors.length > 0
      ? episode.affected_sensors.map(formatChannel).join(", ")
      : formatChannel(episode.channel);
  const jumpChannels =
    episode.affected_sensors.length > 0 ? episode.affected_sensors : [episode.channel];
  const reason = DETECTOR_REASONS[episode.detector] ?? NEUTRAL_DETECTOR_REASON;
  const likelyCause =
    episode.explanation_status === "explained" && episode.likely_cause_label
      ? episode.likely_cause_label
      : null;

  return (
    <div
      className="space-y-1 border-t border-border px-4 py-2.5 text-sm"
      data-testid="detector-episode-card"
    >
      <div className="flex flex-wrap items-center gap-2" data-testid="detector-episode-detector">
        <span className="font-medium">{detectorName(episode.detector)}</span>
        <span className="text-xs text-text-muted">{episode.detector}</span>
      </div>
      <p className="text-text-muted">
        <span className="font-medium text-text">Channels: </span>
        <span data-testid="detector-episode-channels">{channels}</span>
      </p>
      <p className="tabular-nums text-text-muted" data-testid="detector-episode-span">
        {formatEpisodeSpan(episode.start_ts, episode.end_ts)} (
        {formatDuration(episode.duration_seconds)})
      </p>
      <div className="space-y-1 text-text-muted" data-testid="detector-episode-why">
        <p className="font-medium text-text">{episode.headline}</p>
        <p>{reason}</p>
        {likelyCause ? <p>Likely cause: {likelyCause}</p> : null}
      </div>
      <DetectorEvidence recordId={episode.record_id ?? episode.episode_id} />
      <p className="text-xs text-text-muted">
        This kind of check flags a span as a whole: it has no per-reading score and no sample list.
      </p>
      <div data-testid="detector-episode-monitoring-link">
        <MonitoringJumpLink
          timestamp={episode.start_ts}
          channels={jumpChannels}
          episode={{
            start_ts: episode.start_ts,
            end_ts: episode.end_ts,
            record_id: episode.record_id ?? episode.episode_id,
          }}
        />
      </div>
    </div>
  );
}

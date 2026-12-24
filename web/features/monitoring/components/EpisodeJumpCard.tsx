"use client";

import { Card } from "@/components/ui/Card";
import { Skeleton } from "@/components/ui/Skeleton";
import { DetectorEvidence } from "@/features/anomalies/components/DetectorEvidence";
import { useDetectorEvidence } from "@/features/anomalies/hooks/useDetectorEvidence";
import { EpisodeDifferenceChart } from "@/features/monitoring/components/EpisodeDifferenceChart";
import { EpisodeJumpNote } from "@/features/monitoring/components/EpisodeJumpNote";
import { useDetectorSeries } from "@/features/monitoring/hooks/useDetectorSeries";
import type { AnomalyBand } from "@/features/monitoring/lib/anomalyBands";

interface EpisodeJumpCardProps {
  readonly episodeId: string | null;
  readonly from: string;
  readonly to: string;
  readonly windowFrom: Date | null;
  readonly windowTo: Date | null;
  readonly band: AnomalyBand;
  readonly onClear: () => void;
}

/** One sentence per `reason` of the series response (ADR-099 D5). */
const UNAVAILABLE_REASONS: Readonly<Record<string, string>> = {
  no_site_detector_episode: "no site detector episode is linked to it.",
  no_difference_view: "its check has no difference view.",
  no_params: "the check has no stored calibration to draw the band from.",
  no_readings: "no readings of the checked sensors are stored in this window.",
};
const UNKNOWN_REASON = "the server did not provide the series.";

function reasonInWords(reason: string | null): string {
  return (reason !== null ? UNAVAILABLE_REASONS[reason] : undefined) ?? UNKNOWN_REASON;
}

interface DifferencePartProps {
  readonly episodeId: string;
  readonly windowFrom: Date | null;
  readonly windowTo: Date | null;
  readonly band: AnomalyBand;
}

/** Loading, error, unavailable and chart states of the difference series. */
function DifferencePart({ episodeId, windowFrom, windowTo, band }: DifferencePartProps) {
  const query = useDetectorSeries(episodeId, windowFrom, windowTo, true);
  if (query.isLoading) {
    return (
      <div data-testid="difference-loading">
        <Skeleton className="h-56 w-full" />
      </div>
    );
  }
  if (query.isError) {
    return (
      <p role="alert" data-testid="difference-error" className="text-sm text-sev-critical">
        Could not load the difference series.
      </p>
    );
  }
  const series = query.data ?? null;
  if (series === null || !series.available) {
    return (
      <p data-testid="difference-unavailable" className="text-sm text-text-muted">
        The difference cannot be drawn for this episode: {reasonInWords(series?.reason ?? null)}
      </p>
    );
  }
  return <EpisodeDifferenceChart series={series} episodeBand={band} />;
}

/**
 * The Monitoring "Episode" card under the time series (ADR-099 D6): the span note with Clear,
 * the shared detector evidence and, when the episode has a difference view, its difference chart
 * over the page window. Branches only on the response shape, never on a detector id.
 */
export function EpisodeJumpCard({
  episodeId,
  from,
  to,
  windowFrom,
  windowTo,
  band,
  onClear,
}: EpisodeJumpCardProps) {
  // Same query key as DetectorEvidence's own hook, so the card and the component share one request.
  const evidence = useDetectorEvidence(episodeId);
  const hasDifferenceView = evidence.data?.has_difference_view === true;

  return (
    <div data-testid="episode-jump-card">
      <Card title="Episode">
        <EpisodeJumpNote from={from} to={to} onClear={onClear} />
        {episodeId !== null ? (
          <div className="space-y-4">
            <DetectorEvidence recordId={episodeId} />
            {hasDifferenceView ? (
              <DifferencePart
                episodeId={episodeId}
                windowFrom={windowFrom}
                windowTo={windowTo}
                band={band}
              />
            ) : null}
          </div>
        ) : null}
      </Card>
    </div>
  );
}

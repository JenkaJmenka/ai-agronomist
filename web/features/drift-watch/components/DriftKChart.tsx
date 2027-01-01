"use client";

import { useCallback, useMemo, useState } from "react";

import { Skeleton } from "@/components/ui/Skeleton";
import type {
  DriftSeries,
  DriftSeriesEpisode,
  DriftWatchEpisode,
} from "@/features/drift-watch/api/driftWatch";
import { DriftHeadlineNumbers } from "@/features/drift-watch/components/DriftHeadlineNumbers";
import { DriftMainChart } from "@/features/drift-watch/components/DriftMainChart";
import { DriftScoreStrip } from "@/features/drift-watch/components/DriftScoreStrip";
import { DriftYearStrip } from "@/features/drift-watch/components/DriftYearStrip";
import { DriftYearStripPending } from "@/features/drift-watch/components/DriftYearStripPending";
import { useDriftChartWindow } from "@/features/drift-watch/hooks/useDriftChartWindow";
import { useDriftKSlices } from "@/features/drift-watch/hooks/useDriftKSlices";
import { chartMode, dailyMeans, episodeRibbons } from "@/features/drift-watch/lib/driftChartData";
import {
  chartSource,
  episodeFocusMs,
  speedSeries,
} from "@/features/drift-watch/lib/driftChartSource";
import type { ChartWindow } from "@/features/drift-watch/lib/driftChartWindow";
import { formatTs } from "@/features/drift-watch/lib/driftFormat";
import {
  dataEndMs,
  driftDays,
  driftSpan,
  driftSpeedPerDay,
  gapNow,
} from "@/features/drift-watch/lib/driftHeadline";

export type RibbonHref = (episode: DriftSeriesEpisode, window: ChartWindow) => string;

const NO_EPISODES: readonly DriftSeriesEpisode[] = [];

interface DriftKChartProps {
  readonly inputId: string;
  /**
   * The last 13 weeks on the page (the numbers' series, ADR-117 L2). Without `yearBounds` it is
   * the year as well and feeds everything, as before DK-8.
   */
  readonly series: DriftSeries;
  /** The page's episode; null in input mode. */
  readonly episode: DriftWatchEpisode | null;
  readonly highlightKey: string | null;
  /** Chart URL of another stored episode, keeping the current window. */
  readonly ribbonHref?: RibbonHref;
  /** The year's bounds (52 weeks ending at the anchor); given, the page runs on three series. */
  readonly yearBounds?: ChartWindow | null;
  /** The year's series once it has arrived. */
  readonly year?: DriftSeries | null;
  /** The URL window's own series, when the last 13 weeks do not cover it. */
  readonly windowed?: DriftSeries | null;
  /** Message of a failed year request. */
  readonly yearError?: string | null;
  /** Message of a failed window request. */
  readonly windowError?: string | null;
}

function yearOf(series: DriftSeries): ChartWindow | null {
  const fromMs = Date.parse(series.window_start);
  const toMs = Date.parse(series.window_end);
  return Number.isFinite(fromMs) && Number.isFinite(toMs) && toMs > fromMs
    ? { fromMs, toMs }
    : null;
}

/**
 * Layout K of the drift chart page (ADR-117 D5-D9, section 7): three numbers, the year strip, the
 * main chart and the drift-score strip on one time axis. It never fetches: it draws the series it
 * was given, one series per picture (L2). A paired window wider than 3 weeks draws the 24 h mean
 * (ADR-117 A2); the numbers, the year line, the ribbons and the score always use raw readings.
 */
export function DriftKChart({
  inputId,
  series,
  episode,
  highlightKey,
  ribbonHref,
  yearBounds,
  year: yearProp,
  windowed = null,
  yearError = null,
  windowError = null,
}: DriftKChartProps) {
  const threeSeries = yearBounds !== undefined;
  const ownYear = useMemo(() => yearOf(series), [series]);
  const year = threeSeries ? (yearBounds ?? null) : ownYear;
  const yearSeries = threeSeries ? (yearProp ?? null) : series;
  const { window: urlWindow, setWindow } = useDriftChartWindow(year, episodeFocusMs(episode));
  const [preview, setPreview] = useState<ChartWindow | null>(null);
  const shown = preview ?? urlWindow;

  const onCommit = useCallback(
    (win: ChartWindow) => {
      setPreview(null);
      setWindow(win);
    },
    [setWindow],
  );

  const source = shown ? chartSource(shown, { tail: series, windowed, year: yearSeries }) : null;
  const episodes = yearSeries?.episodes ?? source?.series.episodes ?? NO_EPISODES;
  const mode = useMemo(() => chartMode(series), [series]);
  const speedFrom = useMemo(
    () => speedSeries(driftSpan(episode, dataEndMs(series.points)), series, yearSeries),
    [episode, series, yearSeries],
  );
  const headline = useMemo(() => {
    const span = driftSpan(episode, dataEndMs(series.points));
    return {
      gap: gapNow(series, mode),
      days: driftDays(span),
      speed: speedFrom ? driftSpeedPerDay(speedFrom.points, span) : null,
      speedPending: span !== null && speedFrom === null,
    };
  }, [series, episode, mode, speedFrom]);

  const yearPoints = yearSeries?.points;
  const yearLine = useMemo(
    () => (yearPoints ? dailyMeans(yearPoints, (p) => p.dev) : []),
    [yearPoints],
  );
  const yearMarks = useMemo(
    () =>
      year
        ? episodeRibbons(inputId, episodes, year, highlightKey).map((r) => ({
            key: r.key,
            left: r.left,
            width: r.width,
          }))
        : [],
    [inputId, episodes, year, highlightKey],
  );

  const direction = episode ? (episode.direction === "-" ? "-" : "+") : null;
  const { resolution, shownPoints, ribbons, score, hrefFor } = useDriftKSlices({
    inputId,
    source: source?.series ?? null,
    episodes,
    shown,
    mode,
    direction,
    highlightKey,
    ribbonHref,
  });

  if (!year || !shown || series.points.length === 0) {
    return (
      <p data-testid="drift-k-empty" className="text-sm text-text-muted">
        {series.reason ?? "No readings for this input in this year."}
      </p>
    );
  }

  const xRange = [shown.fromMs / 1000, shown.toMs / 1000] as const;
  const syncKey = `drift-k:${inputId}`;
  const mismatch = (source?.series ?? series).replay_mismatch > 0;

  return (
    <div data-testid="drift-k" data-source={source?.name ?? "none"} className="flex flex-col gap-4">
      <DriftHeadlineNumbers
        mode={mode}
        unit={series.unit}
        gap={headline.gap}
        days={headline.days}
        speedPerDay={headline.speed}
        speedPending={headline.speedPending}
        ongoing={episode?.ongoing ?? true}
        episode={episode}
        windowEndMs={shown.toMs}
      />
      {yearSeries ? (
        <DriftYearStrip
          year={year}
          window={shown}
          points={yearLine}
          marks={yearMarks}
          onPreview={setPreview}
          onCommit={onCommit}
        />
      ) : (
        <DriftYearStripPending error={yearError} />
      )}
      {source ? (
        <div className="flex flex-col gap-2">
          <DriftMainChart
            points={shownPoints}
            mode={mode}
            targetChannel={series.target_channel}
            unit={series.unit}
            alertFloor={series.alert_floor}
            xRange={xRange}
            syncKey={syncKey}
            showXAxis={!score.hasScore}
            ribbons={ribbons}
            ongoing={episode?.ongoing ?? false}
            endedText={episode ? formatTs(episode.last_confirmed_ts) : null}
            ribbonHref={hrefFor}
            resolution={resolution}
          />
          <DriftScoreStrip
            score={score}
            detectedTs={episode?.first_detected_ts ?? null}
            xRange={xRange}
            syncKey={syncKey}
          />
        </div>
      ) : (
        <div className="flex flex-col gap-2" data-testid="chart-window-loading">
          {windowError && !yearSeries ? (
            <p role="alert" className="text-sm text-sev-critical">
              Could not load this window: {windowError}
            </p>
          ) : null}
          <Skeleton className="h-96 w-full" />
        </div>
      )}
      {mismatch ? (
        <p data-testid="series-mismatch-note" className="text-xs text-text-muted">
          The lines are a replay from calibration. Replay alarms that are not recorded episodes are
          not shown.
        </p>
      ) : null}
    </div>
  );
}

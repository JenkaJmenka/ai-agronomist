"use client";

import { useCallback, useMemo, useState } from "react";

import type {
  DriftSeries,
  DriftSeriesEpisode,
  DriftWatchEpisode,
} from "@/features/drift-watch/api/driftWatch";
import { DriftHeadlineNumbers } from "@/features/drift-watch/components/DriftHeadlineNumbers";
import { DriftMainChart } from "@/features/drift-watch/components/DriftMainChart";
import { DriftScoreStrip } from "@/features/drift-watch/components/DriftScoreStrip";
import { DriftYearStrip } from "@/features/drift-watch/components/DriftYearStrip";
import { useDriftChartWindow } from "@/features/drift-watch/hooks/useDriftChartWindow";
import {
  chartMode,
  dailyMeans,
  type EpisodeRibbon,
  episodeRibbons,
  pointsInWindow,
  scoreChartData,
} from "@/features/drift-watch/lib/driftChartData";
import {
  type ChartResolution,
  type ChartWindow,
  chartResolution,
} from "@/features/drift-watch/lib/driftChartWindow";
import { formatTs } from "@/features/drift-watch/lib/driftFormat";
import {
  dataEndMs,
  driftDays,
  driftSpan,
  driftSpeedPerDay,
  gapNow,
} from "@/features/drift-watch/lib/driftHeadline";
import { episodeKey } from "@/features/drift-watch/lib/driftSeries";
import { meanPoints } from "@/features/drift-watch/lib/driftSmoothing";

export type RibbonHref = (episode: DriftSeriesEpisode, window: ChartWindow) => string;

interface DriftKChartProps {
  readonly inputId: string;
  /** The year's series (52 weeks); every view below is a slice of it. */
  readonly series: DriftSeries;
  /** The page's episode; null in input mode. */
  readonly episode: DriftWatchEpisode | null;
  readonly highlightKey: string | null;
  /** Chart URL of another stored episode, keeping the current window. */
  readonly ribbonHref?: RibbonHref;
}

function yearOf(series: DriftSeries): ChartWindow | null {
  const fromMs = Date.parse(series.window_start);
  const toMs = Date.parse(series.window_end);
  return Number.isFinite(fromMs) && Number.isFinite(toMs) && toMs > fromMs
    ? { fromMs, toMs }
    : null;
}

/**
 * Layout K of the drift chart page (ADR-117 D5-D9): three numbers, the year strip, the main
 * chart and the drift-score strip on one time axis. It never fetches: moving the window slices
 * the series it was given. A paired window wider than 3 weeks draws the 24 h mean (ADR-117 A2);
 * the numbers, the year line, the ribbons and the score always use the raw readings.
 */
export function DriftKChart({
  inputId,
  series,
  episode,
  highlightKey,
  ribbonHref,
}: DriftKChartProps) {
  const year = useMemo(() => yearOf(series), [series]);
  const focusIso = episode ? (episode.onset_estimate_ts ?? episode.first_detected_ts) : null;
  const focusParsed = focusIso ? Date.parse(focusIso) : Number.NaN;
  const focusMs = Number.isFinite(focusParsed) ? focusParsed : null;
  const { window: urlWindow, setWindow } = useDriftChartWindow(year, focusMs);
  const [preview, setPreview] = useState<ChartWindow | null>(null);
  const shown = preview ?? urlWindow;

  const onCommit = useCallback(
    (win: ChartWindow) => {
      setPreview(null);
      setWindow(win);
    },
    [setWindow],
  );

  const mode = useMemo(() => chartMode(series), [series]);
  const headline = useMemo(() => {
    const span = driftSpan(episode, dataEndMs(series.points));
    return {
      gap: gapNow(series, mode),
      days: driftDays(span),
      speed: driftSpeedPerDay(series.points, span),
    };
  }, [series, episode, mode]);

  const yearLine = useMemo(() => dailyMeans(series.points, (p) => p.dev), [series.points]);
  const yearMarks = useMemo(
    () =>
      year
        ? episodeRibbons(inputId, series.episodes, year, highlightKey).map((r) => ({
            key: r.key,
            left: r.left,
            width: r.width,
          }))
        : [],
    [inputId, series.episodes, year, highlightKey],
  );

  // Parsed once per series: a moving window only compares numbers.
  const pointTimes = useMemo(() => series.points.map((p) => Date.parse(p.ts)), [series.points]);
  // The trailing 24 h mean of a paired series, once per series, never per window move (A2).
  const meanSeries = useMemo(
    () => (mode === "paired" ? meanPoints(series.points, pointTimes) : series.points),
    [mode, series.points, pointTimes],
  );
  const resolution: ChartResolution =
    mode === "deviation" || !shown ? "raw" : chartResolution(shown);
  // The raw readings of the window: the score always, the main chart up to 3 weeks.
  const rawShown = useMemo(
    () => (shown ? pointsInWindow(series.points, shown, pointTimes) : []),
    [series.points, shown, pointTimes],
  );
  const shownPoints = useMemo(
    () =>
      resolution === "raw" || !shown ? rawShown : pointsInWindow(meanSeries, shown, pointTimes),
    [resolution, rawShown, meanSeries, shown, pointTimes],
  );
  const ribbons = useMemo(
    () => (shown ? episodeRibbons(inputId, series.episodes, shown, highlightKey) : []),
    [inputId, series.episodes, shown, highlightKey],
  );
  const direction = episode ? (episode.direction === "-" ? "-" : "+") : null;
  const score = useMemo(
    () =>
      scoreChartData(
        rawShown,
        direction,
        series.h,
        series.episodes.map((e) => e.first_detected_ts),
      ),
    [rawShown, direction, series.h, series.episodes],
  );

  const hrefFor = useMemo(() => {
    if (!ribbonHref || !shown) return undefined;
    const byKey = new Map(
      series.episodes.map((e) => [episodeKey(inputId, e.direction, e.first_detected_ts), e]),
    );
    return (ribbon: EpisodeRibbon) => {
      const ep = byKey.get(ribbon.key);
      return ep ? ribbonHref(ep, shown) : undefined;
    };
  }, [ribbonHref, shown, series.episodes, inputId]);

  if (!year || !shown || series.points.length === 0) {
    return (
      <p data-testid="drift-k-empty" className="text-sm text-text-muted">
        {series.reason ?? "No readings for this input in this year."}
      </p>
    );
  }

  const xRange = [shown.fromMs / 1000, shown.toMs / 1000] as const;
  const syncKey = `drift-k:${inputId}`;

  return (
    <div data-testid="drift-k" className="flex flex-col gap-4">
      <DriftHeadlineNumbers
        mode={mode}
        unit={series.unit}
        gap={headline.gap}
        days={headline.days}
        speedPerDay={headline.speed}
        ongoing={episode?.ongoing ?? true}
      />
      <DriftYearStrip
        year={year}
        window={shown}
        points={yearLine}
        marks={yearMarks}
        onPreview={setPreview}
        onCommit={onCommit}
      />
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
      {series.replay_mismatch > 0 ? (
        <p data-testid="series-mismatch-note" className="text-xs text-text-muted">
          The lines are a replay from calibration. Replay alarms that are not recorded episodes are
          not shown.
        </p>
      ) : null}
    </div>
  );
}

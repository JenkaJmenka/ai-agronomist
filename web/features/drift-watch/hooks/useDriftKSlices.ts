"use client";

import { useMemo } from "react";

import type { DriftSeries, DriftSeriesEpisode } from "@/features/drift-watch/api/driftWatch";
import {
  type ChartMode,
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
import { episodeKey } from "@/features/drift-watch/lib/driftSeries";
import { meanPoints } from "@/features/drift-watch/lib/driftSmoothing";

const NO_POINTS: DriftSeries["points"] = [];

interface SliceInput {
  readonly inputId: string;
  /** The series that draws the main chart and the score strip; null while none covers `shown`. */
  readonly source: DriftSeries | null;
  /** Stored episodes for the ribbons and the detection dots (the year's when it is loaded). */
  readonly episodes: readonly DriftSeriesEpisode[];
  readonly shown: ChartWindow | null;
  readonly mode: ChartMode;
  readonly direction: "+" | "-" | null;
  readonly highlightKey: string | null;
  readonly ribbonHref?: (episode: DriftSeriesEpisode, window: ChartWindow) => string;
}

/**
 * The shown window's slices of one series for the main chart and the score strip (ADR-117 A2,
 * L2). Parsing and the 24 h mean run once per series; a moving window only compares numbers.
 */
export function useDriftKSlices({
  inputId,
  source,
  episodes,
  shown,
  mode,
  direction,
  highlightKey,
  ribbonHref,
}: SliceInput) {
  const points = source?.points ?? NO_POINTS;
  const pointTimes = useMemo(() => points.map((p) => Date.parse(p.ts)), [points]);
  // The trailing 24 h mean of a paired series, once per series, never per window move (A2).
  const meanSeries = useMemo(
    () => (mode === "paired" ? meanPoints(points, pointTimes) : points),
    [mode, points, pointTimes],
  );
  const resolution: ChartResolution =
    mode === "deviation" || !shown ? "raw" : chartResolution(shown);
  // The raw readings of the window: the score always, the main chart up to 3 weeks.
  const rawShown = useMemo(
    () => (shown ? pointsInWindow(points, shown, pointTimes) : []),
    [points, shown, pointTimes],
  );
  const shownPoints = useMemo(
    () =>
      resolution === "raw" || !shown ? rawShown : pointsInWindow(meanSeries, shown, pointTimes),
    [resolution, rawShown, meanSeries, shown, pointTimes],
  );
  const ribbons = useMemo(
    () => (shown ? episodeRibbons(inputId, episodes, shown, highlightKey) : []),
    [inputId, episodes, shown, highlightKey],
  );
  const h = source?.h;
  const score = useMemo(
    () =>
      scoreChartData(
        rawShown,
        direction,
        h,
        episodes.map((e) => e.first_detected_ts),
      ),
    [rawShown, direction, h, episodes],
  );
  const hrefFor = useMemo(() => {
    if (!ribbonHref || !shown) return undefined;
    const byKey = new Map(
      episodes.map((e) => [episodeKey(inputId, e.direction, e.first_detected_ts), e]),
    );
    return (ribbon: EpisodeRibbon) => {
      const ep = byKey.get(ribbon.key);
      return ep ? ribbonHref(ep, shown) : undefined;
    };
  }, [ribbonHref, shown, episodes, inputId]);

  return { resolution, shownPoints, ribbons, score, hrefFor };
}

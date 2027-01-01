"use client";

import { useMemo, useRef, useState } from "react";
import type uPlot from "uplot";

import { chartTokens } from "@/components/charts/chartTheme";
import { UPlotChart } from "@/components/charts/UPlotChart";
import { DriftGutterLabel } from "@/features/drift-watch/components/DriftGutterLabel";
import { DriftYTitle } from "@/features/drift-watch/components/DriftYTitle";
import type { ScoreChartData } from "@/features/drift-watch/lib/driftChartData";
import { axisTickValues, formatTs } from "@/features/drift-watch/lib/driftFormat";
import {
  LINE_COLOR_TOKEN,
  labelTops,
  PLOT_LEFT_PX,
  PLOT_RIGHT_PX,
  type PlotGeometry,
  readPlotGeometry,
  sameGeometry,
  Y_AXIS_SIZE_PX,
  Y_TITLE_ROOM_PX,
} from "@/features/drift-watch/lib/plotGeometry";

/** Tall enough for the y title above the plot and a plot of about 50 px (ADR-117 A5). */
const HEIGHT = 132;
const DASH = [6, 4];
const DOT_SIZE = 8;
const THRESHOLD_IDX = 2;

interface DriftScoreStripProps {
  /** From `scoreChartData` over the shown window. */
  readonly score: ScoreChartData;
  /** The page's episode's detection time (ISO), shown in the caption. */
  readonly detectedTs: string | null;
  /** Fixed x range in unix seconds, shared with the main chart. */
  readonly xRange: readonly [number, number];
  readonly syncKey: string;
}

/**
 * The thin drift-score strip of layout K (ADR-117 D8): the CUSUM statistic, the alert threshold
 * as a dashed line and a dot on it at each stored detection. It draws the shared time axis.
 */
export function DriftScoreStrip({ score, detectedTs, xRange, syncKey }: DriftScoreStripProps) {
  const [geometry, setGeometry] = useState<PlotGeometry | null>(null);
  const setGeometryRef = useRef(setGeometry);
  setGeometryRef.current = setGeometry;

  const { hasThreshold } = score;
  // Read when uPlot asks: a moving window reaches the chart through setData, not a rebuild.
  const rangeRef = useRef(xRange);
  rangeRef.current = xRange;
  const options = useMemo<Omit<uPlot.Options, "width" | "height">>(() => {
    const series: uPlot.Series[] = [
      {},
      {
        label: "drift score",
        stroke: () => chartTokens().chart2,
        width: 1.5,
        spanGaps: false,
        points: { show: false },
      },
    ];
    if (hasThreshold) {
      series.push(
        {
          label: "alert threshold",
          stroke: () => chartTokens().chart3,
          width: 1,
          dash: DASH,
          points: { show: false },
        },
        {
          label: "detected",
          stroke: () => chartTokens().chart3,
          // Points only: no line joins the detections.
          paths: () => null,
          points: {
            show: true,
            size: DOT_SIZE,
            stroke: () => chartTokens().chart3,
            fill: () => chartTokens().chart3,
          },
        },
      );
    }
    return {
      padding: [Y_TITLE_ROOM_PX, PLOT_RIGHT_PX, 0, 0],
      scales: { x: { time: true, range: () => [rangeRef.current[0], rangeRef.current[1]] } },
      series,
      axes: [
        { show: true },
        // No uPlot label: the title is a horizontal span above the axis (DriftYTitle).
        { size: Y_AXIS_SIZE_PX, values: axisTickValues },
      ],
      legend: { show: false },
      cursor: { sync: { key: syncKey } },
      hooks: {
        draw: [
          (u: uPlot) => {
            const next = readPlotGeometry(u, hasThreshold ? [THRESHOLD_IDX] : []);
            setGeometryRef.current((prev) => (sameGeometry(prev, next) ? prev : next));
          },
        ],
      },
    };
  }, [hasThreshold, syncKey]);

  if (!score.hasScore) {
    return (
      <p data-testid="score-none" className="text-xs text-text-muted">
        No drift score for this input.
      </p>
    );
  }

  const rect = geometry?.rect ?? null;
  const [top] = labelTops(geometry, 1, HEIGHT);

  return (
    <div data-testid="chart-score" className="space-y-1">
      <div className="flex gap-3 text-xs text-text-muted" style={{ paddingLeft: PLOT_LEFT_PX }}>
        <span>Drift score (alert when above the line)</span>
        {detectedTs ? (
          <span data-testid="score-detected">detected {formatTs(detectedTs)}</span>
        ) : null}
      </div>
      <div role="img" aria-label="Drift score with the alert threshold" className="relative">
        <UPlotChart data={score.data} options={options} height={HEIGHT} />
        <DriftYTitle rect={rect}>
          {/* s_pos, s_neg and h are sums of residuals standardised by sigma: src/models/drift_watch.py:868, src/api/schemas/drift_watch.py:264-265. */}
          σ
        </DriftYTitle>
        {hasThreshold ? (
          <DriftGutterLabel
            text="alert threshold"
            seriesIdx={THRESHOLD_IDX}
            color={LINE_COLOR_TOKEN.chart3}
            top={top}
            rect={rect}
          />
        ) : null}
      </div>
    </div>
  );
}

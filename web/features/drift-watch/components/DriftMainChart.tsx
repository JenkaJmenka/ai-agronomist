"use client";

import { useMemo, useRef, useState } from "react";
import type uPlot from "uplot";

import { chartTokens } from "@/components/charts/chartTheme";
import { UPlotChart } from "@/components/charts/UPlotChart";
import type { DriftSeriesPoint } from "@/features/drift-watch/api/driftWatch";
import { DriftEpisodeRibbon } from "@/features/drift-watch/components/DriftEpisodeRibbon";
import { DriftGutterLabel } from "@/features/drift-watch/components/DriftGutterLabel";
import { DriftYTitle } from "@/features/drift-watch/components/DriftYTitle";
import {
  type ChartMode,
  type EpisodeRibbon,
  mainChartData,
} from "@/features/drift-watch/lib/driftChartData";
import type { ChartResolution } from "@/features/drift-watch/lib/driftChartWindow";
import { axisTickValues } from "@/features/drift-watch/lib/driftFormat";
import {
  LINE_COLOR_TOKEN,
  type LineColor,
  labelTops,
  PLOT_RIGHT_PX,
  type PlotGeometry,
  readPlotGeometry,
  sameGeometry,
  Y_AXIS_SIZE_PX,
  Y_TITLE_ROOM_PX,
} from "@/features/drift-watch/lib/plotGeometry";

export interface LineLabel {
  readonly text: string;
  readonly seriesIdx: number;
  readonly color: LineColor;
}

/** Space above the plot for the highlighted ribbon's text and the y title (ADR-117 A5). */
const TOP_PAD_PX = Math.max(22, Y_TITLE_ROOM_PX);
const HEIGHT = 360;
const DASH = [6, 4];

const lastFinite = (column: ArrayLike<number | null | undefined>): number | null => {
  for (let i = column.length - 1; i >= 0; i -= 1) {
    const v = column[i];
    if (typeof v === "number" && Number.isFinite(v)) return v;
  }
  return null;
};

const line = (label: string, color: LineColor, width: number, dash?: number[]): uPlot.Series => ({
  label,
  stroke: () => chartTokens()[color],
  width,
  ...(dash ? { dash } : {}),
  spanGaps: false,
  points: { show: false },
});

interface DriftMainChartProps {
  readonly points: readonly DriftSeriesPoint[];
  readonly mode: ChartMode;
  readonly targetChannel: string;
  readonly unit: string;
  readonly alertFloor: number;
  /** Fixed x range in unix seconds, shared with the score strip. */
  readonly xRange: readonly [number, number];
  readonly syncKey: string;
  /** Draw the time axis here (only when the score strip is not shown). */
  readonly showXAxis: boolean;
  readonly ribbons: readonly EpisodeRibbon[];
  readonly ongoing: boolean;
  readonly endedText: string | null;
  readonly ribbonHref?: (ribbon: EpisodeRibbon) => string | undefined;
  /**
   * "raw" readings or their trailing "mean24h" (ADR-117 A2). It reaches uPlot through the data
   * only: the options never depend on it, so a switch never rebuilds the chart.
   */
  readonly resolution: ChartResolution;
}

/**
 * The large chart of layout K (ADR-117 D5, D6): target and reference with the gap filled, or the
 * deviation filled to its zero line with the alert floors. Labels sit in a gutter right of the
 * plot (A4), the unit above the y axis (A5); no legend.
 */
export function DriftMainChart({
  points,
  mode,
  targetChannel,
  unit,
  alertFloor,
  xRange,
  syncKey,
  showXAxis,
  ribbons,
  ongoing,
  endedText,
  ribbonHref,
  resolution,
}: DriftMainChartProps) {
  const [geometry, setGeometry] = useState<PlotGeometry | null>(null);
  const setGeometryRef = useRef(setGeometry);
  setGeometryRef.current = setGeometry;

  const data = useMemo(() => mainChartData(points, mode, alertFloor), [points, mode, alertFloor]);

  // The alert floor on the side the deviation ends on carries the label.
  const floorIdx = mode === "deviation" && (lastFinite(data[1] ?? []) ?? 0) < 0 ? 4 : 3;
  const labels = useMemo<LineLabel[]>(
    () =>
      mode === "paired"
        ? [
            { text: `${targetChannel} (target)`, seriesIdx: 1, color: "chart1" },
            { text: "reference", seriesIdx: 2, color: "chart2" },
          ]
        : [
            { text: `${targetChannel} deviation`, seriesIdx: 1, color: "chart1" },
            { text: "normal", seriesIdx: 2, color: "grid" },
            { text: "alert floor", seriesIdx: floorIdx, color: "chart3" },
          ],
    [mode, targetChannel, floorIdx],
  );

  // The window and the labelled series are read when uPlot asks, so a moving window or a label
  // changing side reaches the chart through setData, never through a rebuild of the options.
  const rangeRef = useRef(xRange);
  rangeRef.current = xRange;
  const labelledRef = useRef<number[]>([]);
  labelledRef.current = labels.map((l) => l.seriesIdx);

  const options = useMemo<Omit<uPlot.Options, "width" | "height">>(() => {
    // Read at draw time, so a theme flip repaints without a rebuild (ADR-118 D6).
    const fill = () => chartTokens().gapFill;
    const series: uPlot.Series[] =
      mode === "paired"
        ? [{}, line("target", "chart1", 2), line("reference", "chart2", 1.5, DASH)]
        : [
            {},
            line("deviation", "chart1", 2),
            line("normal", "grid", 1.5),
            line("+ alert floor", "chart3", 1, DASH),
            line("- alert floor", "chart3", 1, DASH),
          ];
    return {
      padding: [TOP_PAD_PX, PLOT_RIGHT_PX, 0, 0],
      scales: { x: { time: true, range: () => [rangeRef.current[0], rangeRef.current[1]] } },
      series,
      // Two bands so the gap is filled on either side of the crossing.
      bands: [
        { series: [1, 2], fill },
        { series: [2, 1], fill },
      ],
      axes: [
        { show: showXAxis },
        // No uPlot label: the unit is a horizontal span above the axis (DriftYTitle).
        { size: Y_AXIS_SIZE_PX, values: axisTickValues },
      ],
      legend: { show: false },
      cursor: { sync: { key: syncKey } },
      hooks: {
        draw: [
          (u: uPlot) => {
            const next = readPlotGeometry(u, labelledRef.current);
            setGeometryRef.current((prev) => (sameGeometry(prev, next) ? prev : next));
          },
        ],
      },
    };
  }, [mode, syncKey, showXAxis]);

  const tops = labelTops(geometry, labels.length, HEIGHT);
  const rect = geometry?.rect ?? null;
  const yTitle = unit.trim();
  const what = mode === "paired" ? "target and reference" : "deviation from normal";

  return (
    <div data-testid="chart-main" data-mode={mode} data-resolution={resolution}>
      <div
        role="img"
        aria-label={`${targetChannel} in ${unit || "native units"}: ${what}`}
        className="relative"
      >
        <UPlotChart data={data} options={options} height={HEIGHT} />
        <DriftEpisodeRibbon
          ribbons={ribbons}
          rect={rect}
          ongoing={ongoing}
          endedText={endedText}
          ribbonHref={ribbonHref}
        />
        {yTitle ? <DriftYTitle rect={rect}>{yTitle}</DriftYTitle> : null}
        {labels.map((label, i) => (
          <DriftGutterLabel
            key={label.text}
            text={label.text}
            seriesIdx={label.seriesIdx}
            color={LINE_COLOR_TOKEN[label.color]}
            top={tops[i]}
            rect={rect}
            className="font-medium"
          />
        ))}
      </div>
      {resolution === "mean24h" ? (
        <p data-testid="main-resolution" className="mt-1 text-xs text-text-muted">
          Lines show the 24 h mean. Narrow the window to 3 weeks or less to see the hourly readings.
        </p>
      ) : null}
    </div>
  );
}

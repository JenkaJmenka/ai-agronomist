"use client";

import { useMemo, useRef, useState } from "react";
import type uPlot from "uplot";

import { chartTokens } from "@/components/charts/chartTheme";
import { UPlotChart } from "@/components/charts/UPlotChart";
import type { DriftSeriesPoint } from "@/features/drift-watch/api/driftWatch";
import { DriftEpisodeRibbon } from "@/features/drift-watch/components/DriftEpisodeRibbon";
import {
  type ChartMode,
  type EpisodeRibbon,
  mainChartData,
} from "@/features/drift-watch/lib/driftChartData";
import {
  LINE_COLOR_TOKEN,
  type LineColor,
  labelTops,
  type PlotGeometry,
  readPlotGeometry,
  sameGeometry,
  Y_AXIS_LABEL_PX,
  Y_AXIS_SIZE_PX,
} from "@/features/drift-watch/lib/plotGeometry";

export interface LineLabel {
  readonly text: string;
  readonly seriesIdx: number;
  readonly color: LineColor;
}

/** Space above the plot for the highlighted ribbon's text. */
const TOP_PAD_PX = 22;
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
}

/**
 * The large chart of layout K (ADR-117 D5, D6): target and reference with the gap filled, or the
 * deviation filled to its zero line with the alert floors. Labels sit beside the lines; no legend.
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
    const fill = () => chartTokens().episodeBand;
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
      padding: [TOP_PAD_PX, 8, 0, 0],
      scales: { x: { time: true, range: () => [rangeRef.current[0], rangeRef.current[1]] } },
      series,
      // Two bands so the gap is filled on either side of the crossing.
      bands: [
        { series: [1, 2], fill },
        { series: [2, 1], fill },
      ],
      axes: [
        { show: showXAxis },
        { label: unit, size: Y_AXIS_SIZE_PX, labelSize: Y_AXIS_LABEL_PX },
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
  }, [mode, unit, syncKey, showXAxis]);

  const tops = labelTops(geometry, labels.length, HEIGHT);
  const rect = geometry?.rect ?? null;
  const what = mode === "paired" ? "target and reference" : "deviation from normal";

  return (
    <div data-testid="chart-main" data-mode={mode}>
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
        {labels.map((label, i) => (
          <span
            key={label.text}
            data-testid="line-label"
            data-series={label.seriesIdx}
            className="pointer-events-none absolute whitespace-nowrap text-xs font-medium"
            style={{
              color: LINE_COLOR_TOKEN[label.color],
              top: tops[i],
              ...(rect
                ? { left: rect.left + rect.width - 4, transform: "translate(-100%, -50%)" }
                : { right: 12, transform: "translateY(-50%)" }),
            }}
          >
            {label.text}
          </span>
        ))}
      </div>
    </div>
  );
}

/**
 * Layout numbers and plot-area geometry shared by the drift chart K rows (ADR-117 D5-D8): the
 * main chart, its episode ribbon, the drift-score strip and the year strip.
 */

import type uPlot from "uplot";

import { spreadLabels } from "@/features/drift-watch/lib/driftChartData";

/** The uPlot plot area in CSS pixels, relative to the chart's container. */
export interface PlotRect {
  readonly left: number;
  readonly top: number;
  readonly width: number;
  readonly height: number;
}

/** Ribbon height in CSS pixels (ADR-117 D7). */
export const RIBBON_HEIGHT_PX = 6;

/** Width of the K charts' y axis (ticks and values), in CSS pixels. */
export const Y_AXIS_SIZE_PX = 64;
/** Room uPlot reserves for the y axis label beside the axis, in CSS pixels. */
export const Y_AXIS_LABEL_PX = 20;
/** Where the K charts' plot area starts inside their container: axis plus its label. */
export const PLOT_LEFT_PX = Y_AXIS_SIZE_PX + Y_AXIS_LABEL_PX;

/** Vertical gap kept between two line labels, in CSS pixels. */
export const LABEL_GAP_PX = 14;
/** The score strip's threshold label sits this far above its line, in CSS pixels. */
export const THRESHOLD_LABEL_LIFT_PX = 8;

export type LineColor = "chart1" | "chart2" | "chart3" | "grid";

/** The CSS token behind each canvas colour of `chartTokens()`. */
export const LINE_COLOR_TOKEN: Record<LineColor, string> = {
  chart1: "var(--chart-1)",
  chart2: "var(--chart-2)",
  chart3: "var(--chart-3)",
  grid: "var(--chart-grid)",
};

export interface PlotGeometry {
  readonly rect: PlotRect;
  /** Container y of each labelled line's last finite value, null when it has none. */
  readonly ys: readonly (number | null)[];
}

/** Plot rectangle and the last finite value's y pixel of each given series, in CSS pixels. */
export function readPlotGeometry(u: uPlot, seriesIdxs: readonly number[]): PlotGeometry {
  const px = window.devicePixelRatio || 1;
  const rect = {
    left: u.bbox.left / px,
    top: u.bbox.top / px,
    width: u.bbox.width / px,
    height: u.bbox.height / px,
  };
  const ys = seriesIdxs.map((idx) => {
    const column = (u.data[idx] ?? []) as readonly (number | null | undefined)[];
    for (let i = column.length - 1; i >= 0; i -= 1) {
      const v = column[i];
      if (typeof v === "number" && Number.isFinite(v)) return rect.top + u.valToPos(v, "y");
    }
    return null;
  });
  return { rect, ys };
}

export function sameGeometry(a: PlotGeometry | null, b: PlotGeometry): boolean {
  if (!a) return false;
  const r = a.rect;
  return (
    r.left === b.rect.left &&
    r.top === b.rect.top &&
    r.width === b.rect.width &&
    r.height === b.rect.height &&
    a.ys.length === b.ys.length &&
    a.ys.every((y, i) => y === b.ys[i])
  );
}

/** Label centres kept LABEL_GAP_PX apart inside the plot; stacked from the top before a draw. */
export function labelTops(geometry: PlotGeometry | null, count: number, height: number): number[] {
  const half = LABEL_GAP_PX / 2;
  if (!geometry) return spreadLabels(new Array<number>(count).fill(0), LABEL_GAP_PX, half, height);
  const { rect, ys } = geometry;
  const bottom = rect.top + rect.height;
  return spreadLabels(
    ys.map((y) => y ?? bottom),
    LABEL_GAP_PX,
    rect.top + RIBBON_HEIGHT_PX + half,
    bottom - half,
  );
}

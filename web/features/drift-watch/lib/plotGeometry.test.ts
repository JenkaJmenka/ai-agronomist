import type uPlot from "uplot";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  LABEL_GAP_PX,
  labelTops,
  PLOT_LEFT_PX,
  type PlotGeometry,
  RIBBON_HEIGHT_PX,
  readPlotGeometry,
  sameGeometry,
  Y_AXIS_LABEL_PX,
  Y_AXIS_SIZE_PX,
} from "@/features/drift-watch/lib/plotGeometry";

afterEach(() => {
  vi.unstubAllGlobals();
});

const geometry = (over: Partial<PlotGeometry> = {}): PlotGeometry => ({
  rect: { left: 84, top: 22, width: 800, height: 300 },
  ys: [100, null],
  ...over,
});

describe("plot geometry", () => {
  it("reads the plot rectangle and the last finite y of each series", () => {
    vi.stubGlobal("devicePixelRatio", 2);
    const plot = {
      // uPlot's bbox is in device pixels.
      bbox: { left: 168, top: 44, width: 1600, height: 600 },
      data: [
        [1, 2, 3, 4],
        [1, 2, 7, null],
        [null, Number.NaN, null, null],
        [5, 6, 8, Number.POSITIVE_INFINITY],
      ],
      valToPos: (v: number) => v * 10,
    } as unknown as uPlot;

    const read = readPlotGeometry(plot, [1, 2, 3, 9]);
    expect(read.rect).toEqual({ left: 84, top: 22, width: 800, height: 300 });
    // Series 1 ends with null: its last finite value is 7. Series 2 has none; 9 does not exist.
    expect(read.ys).toEqual([22 + 70, null, 22 + 80, null]);
  });

  it("compares two geometries", () => {
    const a = geometry();
    expect(sameGeometry(null, a)).toBe(false);
    expect(sameGeometry(a, geometry())).toBe(true);
    expect(sameGeometry(a, geometry({ rect: { ...a.rect, left: 85 } }))).toBe(false);
    expect(sameGeometry(a, geometry({ rect: { ...a.rect, height: 301 } }))).toBe(false);
    expect(sameGeometry(a, geometry({ ys: [100, 5] }))).toBe(false);
    expect(sameGeometry(a, geometry({ ys: [100] }))).toBe(false);
  });

  it("keeps labels a gap apart inside the plot", () => {
    // Before a draw: stacked from the top of the container, a gap apart.
    expect(labelTops(null, 3, 360)).toEqual([
      LABEL_GAP_PX / 2,
      LABEL_GAP_PX * 1.5,
      LABEL_GAP_PX * 2.5,
    ]);

    // Two lines ending close together move apart by the gap; a line without a value sits low.
    const g = geometry({ ys: [200, 204, null] });
    const tops = labelTops(g, 3, 360);
    expect(tops[1] - tops[0]).toBeCloseTo(LABEL_GAP_PX, 9);
    expect(tops[0]).toBeCloseTo(202 - LABEL_GAP_PX / 2, 9);
    const bottom = g.rect.top + g.rect.height;
    expect(tops[2]).toBe(bottom - LABEL_GAP_PX / 2);

    // Never above the ribbon at the top of the plot.
    const [high] = labelTops(geometry({ ys: [0] }), 1, 360);
    expect(high).toBe(g.rect.top + RIBBON_HEIGHT_PX + LABEL_GAP_PX / 2);
  });

  it("derives the plot left edge from the axis sizes", () => {
    expect(PLOT_LEFT_PX).toBe(Y_AXIS_SIZE_PX + Y_AXIS_LABEL_PX);
    expect(Y_AXIS_SIZE_PX).toBe(64);
    expect(Y_AXIS_LABEL_PX).toBe(20);
  });
});

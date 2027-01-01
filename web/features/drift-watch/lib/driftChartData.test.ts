import { describe, expect, it, vi } from "vitest";

import type { DriftSeriesEpisode, DriftSeriesPoint } from "@/features/drift-watch/api/driftWatch";
import {
  chartMode,
  dailyMeans,
  episodeRibbons,
  mainChartData,
  pointsInWindow,
  RIBBON_LABEL_TOKEN,
  scoreChartData,
  scoreValues,
  spreadLabels,
} from "@/features/drift-watch/lib/driftChartData";
import { DAY_MS, HOUR_MS } from "@/features/drift-watch/lib/driftChartWindow";
import { episodeKey } from "@/features/drift-watch/lib/driftSeries";

const T0 = Date.parse("2026-10-01T00:00:00Z");
const at = (hours: number) => new Date(T0 + hours * HOUR_MS).toISOString();
const pt = (hours: number, fields: Partial<DriftSeriesPoint> = {}): DriftSeriesPoint => ({
  ts: at(hours),
  ...fields,
});
const sec = (hours: number) => (T0 + hours * HOUR_MS) / 1000;

describe("drift chart data", () => {
  it("chooses paired only for paired_probes with a finite reference", () => {
    const pair = [pt(0, { target: 20, reference: null }), pt(1, { target: 21, reference: 20.5 })];
    expect(chartMode({ kind: "paired_probes", points: pair })).toBe("paired");
    // No finite reference anywhere.
    const noRef = [pt(0, { target: 20, reference: null }), pt(1, { target: 21 })];
    expect(chartMode({ kind: "paired_probes", points: noRef })).toBe("deviation");
    const nanRef = [pt(0, { target: 20, reference: Number.NaN })];
    expect(chartMode({ kind: "paired_probes", points: nanRef })).toBe("deviation");
    // A reference without a target on the same point is not a pair.
    const split = [pt(0, { target: 20 }), pt(1, { reference: 20 })];
    expect(chartMode({ kind: "paired_probes", points: split })).toBe("deviation");
    expect(chartMode({ kind: "paired_probes", points: [] })).toBe("deviation");
    // Other kinds are deviation even with both columns.
    expect(chartMode({ kind: "virtual_sensor", points: pair })).toBe("deviation");
    expect(chartMode({ kind: "physics", points: pair })).toBe("deviation");
  });

  it("builds target and reference columns for paired and dev, zero and both floors for deviation", () => {
    const all = [
      pt(0, { target: 99, reference: 99, dev: 9 }),
      pt(1, { target: 20, reference: 19.5, dev: 0.5 }),
      { ts: "not-a-date", target: 1, reference: 1, dev: 1 },
      pt(2, { target: null, reference: 19.4, dev: null }),
      pt(4, { target: 77, reference: 77, dev: 7 }),
    ];
    const inWindow = pointsInWindow(all, { fromMs: T0 + HOUR_MS, toMs: T0 + 2 * HOUR_MS });
    expect(inWindow.map((p) => p.ts)).toEqual([at(1), at(2)]);

    expect(mainChartData(inWindow, "paired", 0.3)).toEqual([
      [sec(1), sec(2)],
      [20, null],
      [19.5, 19.4],
    ]);
    expect(mainChartData(inWindow, "deviation", 0.3)).toEqual([
      [sec(1), sec(2)],
      [0.5, null],
      [0, 0],
      [0.3, 0.3],
      [-0.3, -0.3],
    ]);
  });

  it("takes s_pos for an upward episode, s_neg for a downward one and the larger without an episode", () => {
    const points = [
      pt(0, { s_pos: 1, s_neg: 3 }),
      pt(1, { s_pos: 4, s_neg: 2 }),
      pt(2, { s_pos: null, s_neg: 5 }),
      pt(3, { s_pos: 6 }),
      pt(4, { s_pos: null, s_neg: null }),
    ];
    expect(scoreValues(points, "+")).toEqual([1, 4, null, 6, null]);
    expect(scoreValues(points, "-")).toEqual([3, 2, 5, null, null]);
    expect(scoreValues(points, null)).toEqual([3, 4, 5, 6, null]);
  });

  it("puts one threshold dot at the hour nearest each episode detection and none without h", () => {
    const points = Array.from({ length: 10 }, (_, h) => pt(h, { s_pos: h / 10, s_neg: 0 }));
    const detections = [at(3 + 20 / 60), at(6 + 40 / 60), at(20), "bad"];
    const withH = scoreChartData(points, "+", 2, detections);
    expect(withH.hasScore).toBe(true);
    expect(withH.hasThreshold).toBe(true);
    expect(withH.data).toHaveLength(4);
    expect(withH.data[0]).toEqual(points.map((_, h) => sec(h)));
    expect(withH.data[1]).toEqual(points.map((_, h) => h / 10));
    expect(withH.data[2]).toEqual(points.map(() => 2));
    expect(withH.data[3]).toEqual([null, null, null, 2, null, null, null, 2, null, null]);

    const noH = scoreChartData(points, "+", null, detections);
    expect(noH.hasThreshold).toBe(false);
    expect(noH.data).toHaveLength(2);
    expect(scoreChartData(points, "+", Number.NaN, detections).data).toHaveLength(2);

    const empty = scoreChartData([pt(0), pt(1)], null, 2, [at(0)]);
    expect(empty.hasScore).toBe(false);
    expect(empty.data[3]).toEqual([2, null]);
  });

  it("clips ribbons to the window and marks the highlighted one", () => {
    const day = (d: number) => new Date(T0 + d * DAY_MS).toISOString();
    const win = { fromMs: T0 + 10 * DAY_MS, toMs: T0 + 20 * DAY_MS };
    const episodes: DriftSeriesEpisode[] = [
      { first_detected_ts: day(8), onset_ts: day(5), last_confirmed_ts: day(12), direction: "+" },
      { first_detected_ts: day(15), last_confirmed_ts: null, direction: "-" },
      { first_detected_ts: day(26), onset_ts: day(25), last_confirmed_ts: day(30), direction: "+" },
      {
        first_detected_ts: day(17),
        last_confirmed_ts: day(40),
        direction: "-",
        label: "confirmed_drift",
        suppressed_by: "maintenance",
      },
    ];
    const highlight = episodeKey("in-a", "-", day(17));
    const ribbons = episodeRibbons("in-a", episodes, win, highlight);
    expect(ribbons).toHaveLength(3);
    const [a, b, d] = ribbons;
    expect(a.key).toBe(episodeKey("in-a", "+", day(8)));
    expect(a.left).toBe(0);
    expect(a.width).toBeCloseTo(0.2, 10);
    expect(a.highlighted).toBe(false);
    expect(a.label).toBe("unlabelled");
    expect(a.firstDetectedTs).toBe(day(8));
    expect(b.left).toBeCloseTo(0.5, 10);
    expect(b.width).toBe(0.004);
    expect(b.direction).toBe("-");
    expect(d.left).toBeCloseTo(0.7, 10);
    expect(d.width).toBeCloseTo(0.3, 10);
    expect(d.highlighted).toBe(true);
    expect(d.suppressed).toBe(true);
    expect(d.label).toBe("confirmed_drift");
    expect(a.suppressed).toBe(false);
  });

  it("averages per UTC day and skips days without a finite value", () => {
    const points = [
      pt(1, { dev: 1 }),
      pt(23, { dev: 3 }),
      pt(24, { dev: null }),
      pt(30, { dev: Number.NaN }),
      pt(49, { dev: 5 }),
      pt(50, { dev: null }),
    ];
    expect(dailyMeans(points, (p) => p.dev)).toEqual([
      { ts: "2026-10-01T12:00:00.000Z", value: 2 },
      { ts: "2026-10-03T12:00:00.000Z", value: 5 },
    ]);
    expect(dailyMeans(points, (p) => p.target)).toEqual([]);
  });

  it("keeps labels at least the gap apart inside the bounds", () => {
    // Already apart: unchanged.
    expect(spreadLabels([10, 50], 4, 0, 100)).toEqual([10, 50]);
    // Too close: both move by the same least amount, order kept.
    expect(spreadLabels([10, 11], 4, 0, 100)).toEqual([8.5, 12.5]);
    expect(spreadLabels([11, 10], 4, 0, 100)).toEqual([12.5, 8.5]);
    // At the bounds.
    expect(spreadLabels([1, 2], 4, 0, 100)).toEqual([0, 4]);
    expect(spreadLabels([99, 98], 4, 0, 100)).toEqual([100, 96]);
    expect(spreadLabels([150], 4, 0, 100)).toEqual([100]);
    // Three labels: every neighbour pair at least the gap apart, all inside.
    const ys = spreadLabels([50, 51, 49], 5, 0, 100);
    const sorted = [...ys].sort((p, q) => p - q);
    expect(sorted[1] - sorted[0]).toBeGreaterThanOrEqual(5 - 1e-9);
    expect(sorted[2] - sorted[1]).toBeGreaterThanOrEqual(5 - 1e-9);
    expect(ys[1]).toBeGreaterThan(ys[0]);
    expect(ys[0]).toBeGreaterThan(ys[2]);
    expect(ys[0]).toBeCloseTo(50, 10);
    // Not enough room: spread evenly over the bounds.
    expect(spreadLabels([5, 5, 5], 10, 0, 10)).toEqual([0, 5, 10]);
    expect(spreadLabels([], 4, 0, 100)).toEqual([]);
  });

  it("slices by parsed times without parsing again", () => {
    const points = [pt(0), pt(1), { ts: "not a time" }, pt(2), pt(3), pt(5)];
    const win = { fromMs: T0 + HOUR_MS, toMs: T0 + 3 * HOUR_MS };
    const plain = pointsInWindow(points, win);
    expect(plain.map((p) => p.ts)).toEqual([at(1), at(2), at(3)]);
    const times = points.map((p) => Date.parse(p.ts));

    const parse = vi.spyOn(Date, "parse");
    try {
      const sliced = pointsInWindow(points, win, times);
      expect(parse).not.toHaveBeenCalled();
      expect(sliced).toEqual(plain);
      // Same objects, in order.
      sliced.forEach((p, i) => {
        expect(p).toBe(plain[i]);
      });
    } finally {
      parse.mockRestore();
    }
  });

  it("maps each ribbon label to its token", () => {
    expect(RIBBON_LABEL_TOKEN).toEqual({
      unlabelled: "var(--sev-warning)",
      confirmed_drift: "var(--sev-ok)",
      false_alarm: "var(--text-muted)",
    });
  });
});

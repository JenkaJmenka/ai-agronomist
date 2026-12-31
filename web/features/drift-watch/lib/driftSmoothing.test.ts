import { describe, expect, it } from "vitest";

import type { DriftSeriesPoint } from "@/features/drift-watch/api/driftWatch";
import { DAY_MS, HOUR_MS } from "@/features/drift-watch/lib/driftChartWindow";
import {
  MEAN_MIN_COVER_MS,
  MEAN_SPAN_MS,
  meanPoints,
} from "@/features/drift-watch/lib/driftSmoothing";

const T0 = Date.parse("2026-03-01T00:00:00Z");
const iso = (ms: number) => new Date(ms).toISOString();
const timesOf = (points: readonly DriftSeriesPoint[]) => points.map((p) => Date.parse(p.ts));

describe("drift smoothing", () => {
  it("removes a 24 h swing and keeps the drift", () => {
    expect(MEAN_SPAN_MS).toBe(24 * HOUR_MS);
    const drift = (h: number) => 0.01 * h;
    const points: DriftSeriesPoint[] = Array.from({ length: 10 * 24 }, (_, h) => {
      const swing = 3 * Math.sin((h / 24) * 2 * Math.PI + 0.7);
      return { ts: iso(T0 + h * HOUR_MS), target: 20 + swing + drift(h), reference: 20 + swing };
    });
    const mean = meanPoints(points, timesOf(points));
    expect(mean).toHaveLength(points.length);
    // Before a full day lies behind a point, its window still holds part of a swing.
    expect(Math.abs((mean[20].reference as number) - 20)).toBeGreaterThan(0.01);
    for (let h = 23; h < points.length; h += 1) {
      const ref = mean[h].reference as number;
      const target = mean[h].target as number;
      expect(Math.abs(ref - 20)).toBeLessThan(1e-6);
      // Trailing 24 h mean of the drift: hours h-23 .. h.
      let sum = 0;
      for (let j = h - 23; j <= h; j += 1) sum += drift(j);
      expect(Math.abs(target - ref - sum / 24)).toBeLessThan(1e-9);
    }
  });

  it("gives no mean until 18 h of readings lie behind a point, also after a gap", () => {
    expect(MEAN_MIN_COVER_MS).toBe(18 * HOUR_MS);
    // Hourly from hour 0 to 47, nothing for hours 48..71, hourly again from hour 72 to 120.
    const hours = [
      ...Array.from({ length: 48 }, (_, h) => h),
      ...Array.from({ length: 49 }, (_, h) => 72 + h),
    ];
    const points: DriftSeriesPoint[] = hours.map((h) => ({
      ts: iso(T0 + h * HOUR_MS),
      target: h,
      reference: 1,
    }));
    const mean = meanPoints(points, timesOf(points));
    const at = (h: number) => mean[hours.indexOf(h)];
    // The first 18 h of the series are empty; hour 18 reaches back exactly 18 h.
    for (let h = 0; h < 18; h += 1) {
      expect(at(h).target).toBeNull();
      expect(at(h).reference).toBeNull();
    }
    expect(at(18).target).toBeCloseTo(9, 12);
    expect(at(18).reference).toBe(1);
    // After the gap the window holds only readings from hour 72: empty until hour 90.
    for (let h = 72; h < 90; h += 1) {
      expect(at(h).target).toBeNull();
      expect(at(h).reference).toBeNull();
    }
    expect(at(90).target).toBeCloseTo(81, 12);
    expect(at(90).reference).toBe(1);
    // A full window: mean of hours 97..120.
    expect(at(120).target).toBeCloseTo(108.5, 12);
  });

  it("averages only finite readings and leaves the other fields unchanged", () => {
    const points: DriftSeriesPoint[] = Array.from({ length: 30 }, (_, h) => ({
      ts: iso(T0 + h * HOUR_MS),
      // The target is missing or not finite at every odd hour; the reference only at hour 29.
      target: h % 2 === 0 ? h : h % 4 === 1 ? null : Number.NaN,
      reference: h === 29 ? undefined : 2,
      dev: h * 0.5,
      s_pos: h,
      s_neg: -h,
    }));
    points.push({ ts: "not-a-date", target: 1000, reference: 1000, dev: 7, s_pos: 1 });
    const times = timesOf(points);
    const mean = meanPoints(points, times);
    expect(mean).toHaveLength(31);
    // Hour 29: window hours 6..29, finite targets are the even hours 6..28.
    let sum = 0;
    for (let h = 6; h <= 28; h += 2) sum += h;
    expect(mean[29].target).toBeCloseTo(sum / 12, 12);
    expect(mean[29].reference).toBe(2);
    // A point without a time gets null for both and copies the rest.
    expect(mean[30]).toEqual({
      ts: "not-a-date",
      target: null,
      reference: null,
      dev: 7,
      s_pos: 1,
    });
    // Every other field is the input's, in the same order, on new objects.
    mean.forEach((p, i) => {
      const { target: _t, reference: _r, ...rest } = points[i];
      const { target: _mt, reference: _mr, ...meanRest } = p;
      expect(meanRest).toEqual(rest);
      expect(p).not.toBe(points[i]);
    });
    // The input is not changed.
    expect(points[29].target).toBeNull();
    expect(points[27].target).toBe(Number.NaN);
    expect(DAY_MS).toBe(MEAN_SPAN_MS);
  });
});

import { describe, expect, it } from "vitest";

import { differenceXRange, toDifferenceData } from "@/features/monitoring/lib/differenceSeries";

describe("differenceSeries", () => {
  it("maps points to aligned arrays and keeps nulls", () => {
    const data = toDifferenceData([
      { ts: "2026-06-02T00:00:00+00:00", residual: 1.5, centre: 0.2, lower: -0.8, upper: 1.2 },
      { ts: "2026-06-02T00:10:00Z", residual: null, centre: 0.25, lower: null, upper: 1.25 },
      { ts: "2026-06-02T00:20:00Z", residual: -0.4, centre: null, lower: -0.7, upper: null },
    ]);
    const t0 = Date.parse("2026-06-02T00:00:00Z") / 1000;
    expect(data).toEqual([
      [t0, t0 + 600, t0 + 1200],
      [1.5, null, -0.4],
      [0.2, 0.25, null],
      [-0.8, null, -0.7],
      [1.2, 1.25, null],
    ]);
  });

  it("takes the x range from the served window", () => {
    expect(
      differenceXRange({
        window_start: "2026-06-01T22:00:00Z",
        window_end: "2026-06-02T06:00:00Z",
      }),
    ).toEqual([
      Date.parse("2026-06-01T22:00:00Z") / 1000,
      Date.parse("2026-06-02T06:00:00Z") / 1000,
    ]);
    expect(differenceXRange({ window_start: null, window_end: "2026-06-02T06:00:00Z" })).toBeNull();
    expect(
      differenceXRange({
        window_start: "2026-06-02T06:00:00Z",
        window_end: "2026-06-02T06:00:00Z",
      }),
    ).toBeNull();
  });
});

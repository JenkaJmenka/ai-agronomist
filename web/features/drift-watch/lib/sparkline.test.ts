import { describe, expect, it } from "vitest";

import { sparklinePath, sparklineSpan, zeroY } from "@/features/drift-watch/lib/sparkline";

const T0 = Date.parse("2026-10-01T00:00:00Z");
const HOUR = 3600_000;
const WINDOW = { startMs: T0, endMs: T0 + 10 * HOUR };
const at = (h: number) => new Date(T0 + h * HOUR).toISOString();

describe("sparkline geometry", () => {
  it("scales points across the window and keeps zero in range", () => {
    // All values positive: 0 must still be the bottom of the range.
    const points = [
      { ts: at(0), value: 1 },
      { ts: at(5), value: 2 },
      { ts: at(10), value: 4 },
    ];
    expect(sparklinePath(points, WINDOW, 100, 20)).toBe("M0 15 L50 10 L100 0");
    expect(zeroY(points, 20)).toBe(20);

    // Mixed signs: the range is min..max and zero sits between.
    const mixed = [
      { ts: at(0), value: -1 },
      { ts: at(10), value: 3 },
    ];
    expect(sparklinePath(mixed, WINDOW, 100, 20)).toBe("M0 20 L100 0");
    expect(zeroY(mixed, 20)).toBe(15);
  });

  it("breaks the line at a null value", () => {
    const points = [
      { ts: at(0), value: 1 },
      { ts: at(2), value: 2 },
      { ts: at(4), value: null },
      { ts: at(6), value: 2 },
      { ts: at(8), value: undefined },
      { ts: at(10), value: 1 },
    ];
    const d = sparklinePath(points, WINDOW, 100, 20);
    expect(d).toBe("M0 10 L20 0 M60 0 M100 10");
    expect(d?.match(/M/g)).toHaveLength(3);
  });

  it("returns null without a finite value", () => {
    expect(sparklinePath([], WINDOW, 100, 20)).toBeNull();
    expect(
      sparklinePath(
        [
          { ts: at(1), value: null },
          { ts: at(2), value: Number.NaN },
        ],
        WINDOW,
        100,
        20,
      ),
    ).toBeNull();
    expect(zeroY([{ ts: at(1), value: null }], 20)).toBeNull();
  });

  it("clips the span to the window and drops one outside it", () => {
    expect(sparklineSpan(at(2), at(4), WINDOW, 100)).toEqual({ x: 20, w: 20 });
    // Starts before the window: clipped at the left edge.
    expect(sparklineSpan(at(-5), at(3), WINDOW, 100)).toEqual({ x: 0, w: 30 });
    // Runs past the window: clipped at the right edge.
    expect(sparklineSpan(at(8), at(20), WINDOW, 100)).toEqual({ x: 80, w: 20 });
    // A point-like span keeps a minimum width of 1.
    expect(sparklineSpan(at(5), at(5), WINDOW, 100)).toEqual({ x: 50, w: 1 });
    // Entirely outside, or unparseable: no span.
    expect(sparklineSpan(at(-9), at(-2), WINDOW, 100)).toBeNull();
    expect(sparklineSpan(at(11), at(12), WINDOW, 100)).toBeNull();
    expect(sparklineSpan("not a date", at(3), WINDOW, 100)).toBeNull();
  });
});

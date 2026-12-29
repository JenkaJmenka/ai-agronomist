import { describe, expect, it } from "vitest";

import { areaBetweenPath, linePaths, sharedRange } from "@/features/drift-watch/lib/miniChart";

const HOUR = 3600_000;
const WINDOW = { startMs: 0, endMs: 10 * HOUR };
const hours = (...hs: number[]) => hs.map((h) => h * HOUR);

describe("mini chart geometry", () => {
  it("scales several lines on one shared range without forcing zero in", () => {
    const rising = [2, 3, 4];
    const falling = [4, 3, 2];
    expect(sharedRange([rising, falling])).toEqual({ lo: 2, hi: 4 });
    // 2 is the bottom (y = 20) and 4 the top (y = 0): zero is not pulled into the range.
    expect(linePaths([rising, falling], hours(0, 5, 10), WINDOW, 100, 20)).toEqual([
      "M0 20 L50 10 L100 0",
      "M0 0 L50 10 L100 20",
    ]);
    // A second column with a larger span rescales the first one too.
    expect(linePaths([rising, [0, 8]], hours(0, 5, 10), WINDOW, 100, 20)[0]).toBe(
      "M0 15 L50 12.5 L100 10",
    );
    // A flat range is widened by 1 each side.
    expect(sharedRange([[5, 5]])).toEqual({ lo: 4, hi: 6 });
    expect(linePaths([[5, 5]], hours(0, 10), WINDOW, 100, 20)).toEqual(["M0 10 L100 10"]);
  });

  it("breaks a line at a null value", () => {
    const [path] = linePaths([[1, null, 3, 4]], hours(0, 3, 6, 10), WINDOW, 100, 20);
    expect(path).toBe("M0 20 M60 6.67 L100 0");
    expect(linePaths([[null, null]], hours(0, 10), WINDOW, 100, 20)).toEqual([null]);
  });

  it("closes the area only where both columns are finite", () => {
    const range = { lo: 2, hi: 4 };
    // Both finite only at hours 0 and 2: one polygon over those two samples.
    expect(
      areaBetweenPath([4, 4, null, 4], [2, 2, 2, null], hours(0, 2, 5, 10), WINDOW, 100, 20, range),
    ).toBe("M0 0 L20 0 L20 20 L0 20 Z");
    // A gap in the upper column splits the area into two closed polygons.
    expect(
      areaBetweenPath(
        [4, 4, null, 4, 4],
        [2, 2, 2, 2, 2],
        hours(0, 2, 5, 8, 10),
        WINDOW,
        100,
        20,
        range,
      ),
    ).toBe("M0 0 L20 0 L20 20 L0 20 Z M80 0 L100 0 L100 20 L80 20 Z");
    expect(areaBetweenPath([4, null], [null, 2], hours(0, 10), WINDOW, 100, 20, range)).toBeNull();
  });
});

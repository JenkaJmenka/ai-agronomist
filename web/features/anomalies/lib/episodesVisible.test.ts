import { describe, expect, it } from "vitest";

import {
  type ChartMode,
  episodesVisible,
  type TableMode,
  type ViewMode,
} from "@/features/anomalies/lib/episodesVisible";

const CASES: ReadonlyArray<readonly [ViewMode, ChartMode, TableMode, boolean]> = [
  ["graphical", "episodes", "episodes", true],
  ["graphical", "episodes", "grouped", true],
  ["graphical", "samples", "episodes", false],
  ["graphical", "samples", "grouped", false],
  ["table", "episodes", "episodes", true],
  ["table", "episodes", "grouped", false],
  ["table", "samples", "episodes", true],
  ["table", "samples", "grouped", false],
];

describe("episodesVisible", () => {
  it.each(CASES)("%s / chart %s / table %s -> %s", (view, chartMode, tableMode, expected) => {
    expect(episodesVisible(view, chartMode, tableMode)).toBe(expected);
  });
});

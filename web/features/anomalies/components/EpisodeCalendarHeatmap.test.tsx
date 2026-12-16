import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { EpisodeCalendarHeatmap } from "@/features/anomalies/components/EpisodeCalendarHeatmap";
import {
  hoursPerDay,
  type OverviewSpan,
  utcDaysOfWindow,
} from "@/features/anomalies/lib/episodeOverview";

// The shared vitest setup has no RTL auto-cleanup (see SensorTile.test.tsx).
afterEach(cleanup);

// 2026-12-02 is a Wednesday; the window runs to Sunday 2026-12-13 (12 days).
const FROM = "2026-12-02T00:00:00Z";
const TO = "2026-12-13T23:00:00Z";
const SPANS: OverviewSpan[] = [
  // 8 h on Monday 2026-12-07: the maximum day.
  {
    detector: "alpha_one",
    start_ts: "2026-12-07T02:00:00Z",
    end_ts: "2026-12-07T10:00:00Z",
    verdict: null,
  },
  // 1 h on Thursday 2026-12-03.
  {
    detector: "beta",
    start_ts: "2026-12-03T05:00:00Z",
    end_ts: "2026-12-03T06:00:00Z",
    verdict: null,
  },
  // A zero-length episode on 2026-12-05: episodes but 0 hours.
  {
    detector: "beta",
    start_ts: "2026-12-05T05:00:00Z",
    end_ts: "2026-12-05T05:00:00Z",
    verdict: null,
  },
];
const DAYS = utcDaysOfWindow(FROM, TO);
const DATA = hoursPerDay(SPANS, DAYS, FROM, TO);

function renderHeatmap(selectedDay: string | null = null, onSelectDay = vi.fn()) {
  render(
    <EpisodeCalendarHeatmap days={DATA} selectedDay={selectedDay} onSelectDay={onSelectDay} />,
  );
  return onSelectDay;
}

describe("EpisodeCalendarHeatmap", () => {
  it("renders one square per day of the window", () => {
    renderHeatmap();
    expect(DAYS).toHaveLength(12);
    const squares = screen.getAllByRole("button");
    expect(squares).toHaveLength(12);
    for (const day of DAYS) expect(screen.getByTestId(`heatmap-day-${day}`)).toBeTruthy();
  });

  it("puts Mondays in the first row and Sundays in the last", () => {
    renderHeatmap();
    const monday = screen.getByTestId("heatmap-row-0");
    expect(monday.querySelector("[data-testid='heatmap-day-2026-12-07']")).not.toBeNull();
    // The window starts on a Wednesday: that day is in the third row, not the first.
    expect(monday.querySelector("[data-testid='heatmap-day-2026-12-02']")).toBeNull();
    expect(
      screen.getByTestId("heatmap-row-2").querySelector("[data-testid='heatmap-day-2026-12-02']"),
    ).not.toBeNull();
    expect(
      screen.getByTestId("heatmap-row-6").querySelector("[data-testid='heatmap-day-2026-12-13']"),
    ).not.toBeNull();
  });

  it("shades the maximum day darkest and an empty day with the border only", () => {
    renderHeatmap();
    const max = screen.getByTestId("heatmap-day-2026-12-07");
    expect(max.dataset.level).toBe("4");
    expect(max.style.background).toBe("color-mix(in srgb, var(--accent) 95%, transparent)");
    const empty = screen.getByTestId("heatmap-day-2026-12-04");
    expect(empty.dataset.level).toBe("0");
    expect(empty.style.background).toBe("transparent");
    expect(empty.style.borderColor).toBe("var(--border)");
    // Episodes with 0 hours still get the lightest non-empty shade.
    expect(screen.getByTestId("heatmap-day-2026-12-05").dataset.level).toBe("1");
    expect(screen.getByTestId("heatmap-legend-max").textContent).toBe("max 8 h");
  });

  it("labels each square with its episode count and hours", () => {
    renderHeatmap();
    expect(screen.getByTestId("heatmap-day-2026-12-07").getAttribute("aria-label")).toBe(
      "2026-12-07: 1 episodes, 8 h",
    );
    expect(screen.getByTestId("heatmap-day-2026-12-04").getAttribute("aria-label")).toBe(
      "2026-12-04: 0 episodes, 0 h",
    );
  });

  it("calls onSelectDay with the clicked day and marks the selected day", () => {
    const onSelectDay = renderHeatmap("2026-12-03");
    fireEvent.click(screen.getByTestId("heatmap-day-2026-12-07"));
    expect(onSelectDay).toHaveBeenCalledTimes(1);
    expect(onSelectDay).toHaveBeenCalledWith("2026-12-07");
    expect(screen.getByTestId("heatmap-day-2026-12-03").getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByTestId("heatmap-day-2026-12-07").getAttribute("aria-pressed")).toBe("false");
  });
});

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { EpisodesPerDayChart } from "@/features/anomalies/components/EpisodesPerDayChart";
import {
  episodesPerDay,
  type OverviewSpan,
  utcDaysOfWindow,
} from "@/features/anomalies/lib/episodeOverview";

// The shared vitest setup has no RTL auto-cleanup (see SensorTile.test.tsx).
afterEach(cleanup);

function span(detector: string, start: string): OverviewSpan {
  return { detector, start_ts: start, end_ts: start, verdict: null };
}

// Five-day window; episodes only on the 2nd and 4th day.
const DAYS = utcDaysOfWindow("2026-12-01T00:00:00Z", "2026-12-05T12:00:00Z");
const SPANS: OverviewSpan[] = [
  span("zeta_watch", "2026-12-02T01:00:00Z"),
  span("alpha_one", "2026-12-02T02:00:00Z"),
  span("alpha_one", "2026-12-02T03:00:00Z"),
  span("alpha_one", "2026-12-04T05:00:00Z"),
];
const DATA = episodesPerDay(SPANS, DAYS);

function renderChart(selectedDay: string | null = null, onSelectDay = vi.fn()) {
  render(<EpisodesPerDayChart days={DATA} selectedDay={selectedDay} onSelectDay={onSelectDay} />);
  return onSelectDay;
}

describe("EpisodesPerDayChart", () => {
  it("renders one column per day of the window, empty days included", () => {
    renderChart();
    const columns = screen.getAllByRole("button");
    expect(DAYS).toHaveLength(5);
    expect(columns).toHaveLength(5);
    expect(columns.map((c) => c.getAttribute("aria-label"))).toEqual([
      "2026-12-01: 0 episodes",
      "2026-12-02: 3 episodes",
      "2026-12-03: 0 episodes",
      "2026-12-04: 1 episodes",
      "2026-12-05: 0 episodes",
    ]);
  });

  it("stacks one segment per detector with its palette colour and proportional height", () => {
    renderChart();
    const column = screen.getByTestId("episodes-day-2026-12-02");
    const segments = [
      ...column.querySelectorAll<HTMLElement>("[data-testid='episodes-day-segment']"),
    ];
    expect(segments.map((s) => s.dataset.detector)).toEqual(["alpha_one", "zeta_watch"]);
    // Sorted by name: alpha_one → --chart-1, zeta_watch → --chart-2.
    expect(segments[0]?.style.background).toBe("var(--chart-1)");
    expect(segments[1]?.style.background).toBe("var(--chart-2)");
    // The day's maximum is 3: 2/3 and 1/3 of the column.
    expect(Number.parseFloat(segments[0]?.style.height ?? "")).toBeCloseTo(66.667, 2);
    expect(Number.parseFloat(segments[1]?.style.height ?? "")).toBeCloseTo(33.333, 2);
    // An empty day has no segment.
    expect(
      screen
        .getByTestId("episodes-day-2026-12-03")
        .querySelectorAll("[data-testid='episodes-day-segment']"),
    ).toHaveLength(0);
    expect(screen.getByTestId("episodes-per-day-max").textContent).toBe("3");
  });

  it("calls onSelectDay with the clicked day and marks the selected day", () => {
    const onSelectDay = renderChart("2026-12-04");
    fireEvent.click(screen.getByRole("button", { name: "2026-12-03: 0 episodes" }));
    expect(onSelectDay).toHaveBeenCalledTimes(1);
    expect(onSelectDay).toHaveBeenCalledWith("2026-12-03");
    expect(screen.getByTestId("episodes-day-2026-12-04").getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByTestId("episodes-day-2026-12-02").getAttribute("aria-pressed")).toBe(
      "false",
    );
  });

  it("names every detector of the data in the legend", () => {
    renderChart();
    const items = screen.getAllByTestId("episodes-per-day-legend-item");
    expect(items.map((i) => i.textContent)).toEqual(["alpha one", "zeta watch"]);
  });

  it("thins the x labels on a long window", () => {
    const days = utcDaysOfWindow("2026-10-01T00:00:00Z", "2026-12-29T00:00:00Z");
    render(
      <EpisodesPerDayChart
        days={episodesPerDay([], days)}
        selectedDay={null}
        onSelectDay={vi.fn()}
      />,
    );
    expect(screen.getAllByRole("button")).toHaveLength(days.length);
    expect(screen.getAllByTestId("episodes-per-day-x-label").length).toBeLessThanOrEqual(8);
    expect(screen.getByTestId("episodes-per-day-empty")).toBeTruthy();
  });
});

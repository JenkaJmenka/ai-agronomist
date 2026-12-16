import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EpisodeSpan } from "@/features/anomalies/api/episodeSpans";
import { EpisodeOverviewCard } from "@/features/anomalies/components/EpisodeOverviewCard";
import type { EpisodeSpansState } from "@/features/anomalies/hooks/useEpisodeSpans";

const mocks = vi.hoisted(() => ({ spans: vi.fn() }));

vi.mock("@/features/anomalies/hooks/useEpisodeSpans", () => ({
  useEpisodeSpans: mocks.spans,
}));

// The shared vitest setup has no RTL auto-cleanup (see SensorTile.test.tsx).
afterEach(cleanup);

const WINDOW_START = "2026-12-01T00:00:00Z";
const WINDOW_END = "2026-12-05T12:00:00Z";

const BASE: EpisodeSpansState = {
  spans: [],
  truncated: false,
  isLoading: false,
  isRefetching: false,
  isError: false,
  error: null,
};

function span(over: Partial<EpisodeSpan> & Pick<EpisodeSpan, "episode_id">): EpisodeSpan {
  return {
    record_id: null,
    channel: "sensor_a",
    detector: "alpha_one",
    start_ts: "2026-12-02T01:00:00Z",
    end_ts: "2026-12-02T02:30:00Z",
    verdict: null,
    ...over,
  };
}

const SPANS: EpisodeSpan[] = [
  span({
    episode_id: "e1",
    detector: "alpha_one",
    channel: "sensor_a",
    start_ts: "2026-12-02T01:00:00Z",
    end_ts: "2026-12-02T02:30:00Z",
    verdict: "confirmed_anomaly",
  }),
  span({
    episode_id: "e2",
    detector: "beta_two",
    channel: "sensor_b",
    start_ts: "2026-12-02T09:15:00Z",
    end_ts: "2026-12-02T10:45:00Z",
    verdict: "false_positive",
  }),
  span({
    episode_id: "e3",
    detector: "alpha_one",
    channel: "sensor_c",
    start_ts: "2026-12-04T05:00:00Z",
    end_ts: "2026-12-04T06:00:00Z",
    verdict: null,
  }),
];

function renderCard(state: Partial<EpisodeSpansState> = {}, onShowDay = vi.fn()) {
  mocks.spans.mockReturnValue({ ...BASE, ...state });
  const utils = render(
    <EpisodeOverviewCard
      windowStart={WINDOW_START}
      windowEnd={WINDOW_END}
      threshold={0.5}
      enabled
      onShowDay={onShowDay}
    />,
  );
  return { ...utils, onShowDay };
}

function tab(name: string): HTMLElement {
  return within(screen.getByRole("tablist", { name: "Episode view" })).getByRole("tab", { name });
}

describe("EpisodeOverviewCard", () => {
  beforeEach(() => {
    mocks.spans.mockReset();
  });

  it("selects the per-day view (A) by default", () => {
    renderCard({ spans: SPANS });
    expect(screen.getByText("Episodes overview")).toBeTruthy();
    expect(tab("Per day").getAttribute("aria-selected")).toBe("true");
    expect(tab("Calendar").getAttribute("aria-selected")).toBe("false");
    expect(tab("Detector x week").getAttribute("aria-selected")).toBe("false");
    expect(screen.getByTestId("episodes-per-day-chart")).toBeTruthy();
    expect(screen.queryByTestId("episode-calendar-heatmap")).toBeNull();
    expect(screen.getByTestId("review-status-bar")).toBeTruthy();
  });

  it("switches to the calendar and the detector x week views", () => {
    renderCard({ spans: SPANS });

    fireEvent.click(tab("Calendar"));
    expect(tab("Calendar").getAttribute("aria-selected")).toBe("true");
    expect(tab("Per day").getAttribute("aria-selected")).toBe("false");
    expect(screen.getByTestId("episode-calendar-heatmap")).toBeTruthy();
    expect(screen.queryByTestId("episodes-per-day-chart")).toBeNull();

    fireEvent.click(tab("Detector x week"));
    expect(tab("Detector x week").getAttribute("aria-selected")).toBe("true");
    expect(tab("Calendar").getAttribute("aria-selected")).toBe("false");
    expect(screen.getByTestId("detector-week-matrix")).toBeTruthy();
    expect(screen.queryByTestId("episode-calendar-heatmap")).toBeNull();
  });

  it("shows a skeleton while loading", () => {
    const { container } = renderCard({ isLoading: true });
    expect(screen.getByTestId("episode-overview-loading")).toBeTruthy();
    expect(container.querySelector(".animate-pulse")).not.toBeNull();
    expect(screen.queryByTestId("review-status-bar")).toBeNull();
    expect(screen.queryByRole("tablist")).toBeNull();
  });

  it("shows an inline message on error and does not throw", () => {
    expect(() =>
      renderCard({ isError: true, error: new Error("Episode spans request failed (500)") }),
    ).not.toThrow();
    expect(screen.getByText("Episodes overview")).toBeTruthy();
    expect(screen.getByTestId("episode-overview-error").textContent).toBe(
      "Could not load the episode overview.",
    );
    expect(screen.queryByRole("tablist")).toBeNull();
  });

  it("shows the zero bar and the empty message when there are no spans", () => {
    renderCard({ spans: [] });
    expect(screen.getByTestId("episode-overview-empty").textContent).toBe(
      "No episodes in this window.",
    );
    for (const key of ["real", "false", "unclear", "not-reviewed"]) {
      expect(screen.getByTestId(`review-status-${key}`).textContent).toMatch(/0$/);
    }
    expect(screen.getByTestId("review-status-track").children).toHaveLength(0);
    expect(screen.queryByTestId("episode-overview-truncated")).toBeNull();
  });

  it("shows the truncation note only when the spans were truncated", () => {
    renderCard({ spans: SPANS, truncated: false });
    expect(screen.queryByTestId("episode-overview-truncated")).toBeNull();
    cleanup();

    renderCard({ spans: SPANS, truncated: true });
    const note = screen.getByTestId("episode-overview-truncated").textContent ?? "";
    expect(note).not.toMatch(/\d/);
    expect(note).toMatch(/only part of the period/i);
    expect(note).toMatch(/narrow/i);
  });

  it("lists the spans of a selected day and shows that UTC day", () => {
    const { onShowDay } = renderCard({ spans: SPANS });
    expect(screen.queryByTestId("episode-day-list")).toBeNull();

    fireEvent.click(screen.getByTestId("episodes-day-2026-12-02"));
    const items = screen.getAllByTestId("episode-day-item");
    expect(items).toHaveLength(2);
    expect(items[0]?.textContent).toBe("alpha onesensor_a01:00–02:30Real");
    expect(items[1]?.textContent).toBe("beta twosensor_b09:15–10:45False");

    fireEvent.click(screen.getByRole("button", { name: "Show this day" }));
    expect(onShowDay).toHaveBeenCalledTimes(1);
    const [from, to] = onShowDay.mock.calls[0] as [Date, Date];
    expect(from.toISOString()).toBe("2026-12-02T00:00:00.000Z");
    expect(to.toISOString()).toBe("2026-12-03T00:00:00.000Z");
  });

  it("clears the selected day when the threshold changes", () => {
    const { rerender, onShowDay } = renderCard({ spans: SPANS });
    fireEvent.click(screen.getByTestId("episodes-day-2026-12-04"));
    expect(screen.getAllByTestId("episode-day-item")).toHaveLength(1);

    rerender(
      <EpisodeOverviewCard
        windowStart={WINDOW_START}
        windowEnd={WINDOW_END}
        threshold={0.7}
        enabled
        onShowDay={onShowDay}
      />,
    );
    expect(screen.queryByTestId("episode-day-list")).toBeNull();
  });

  it("renders a detector name it has never seen with no code change", () => {
    const unknown = span({
      episode_id: "e9",
      detector: "quantum_flux_probe",
      channel: "sensor_z",
      start_ts: "2026-12-03T04:00:00Z",
      end_ts: "2026-12-03T04:30:00Z",
      verdict: "unclear",
    });
    renderCard({ spans: [unknown] });

    expect(screen.getByTestId("episodes-per-day-legend").textContent).toContain(
      "quantum flux probe",
    );
    fireEvent.click(screen.getByTestId("episodes-day-2026-12-03"));
    expect(screen.getByTestId("episode-day-item").textContent).toBe(
      "quantum flux probesensor_z04:00–04:30Unclear",
    );

    fireEvent.click(tab("Detector x week"));
    const row = screen.getByTestId("detector-week-matrix-row");
    expect(row.textContent).toContain("quantum flux probe");
  });
});

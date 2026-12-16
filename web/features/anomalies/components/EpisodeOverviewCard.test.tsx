import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { NuqsTestingAdapter, type UrlUpdateEvent } from "nuqs/adapters/testing";
import type { ReactNode } from "react";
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

const PERIOD_URL = "?from=2026-12-01T00:00:00.000Z&to=2026-12-05T12:00:00.000Z";

function renderCard(state: Partial<EpisodeSpansState> = {}, searchParams = PERIOD_URL) {
  mocks.spans.mockReturnValue({ ...BASE, ...state });
  const onUrlUpdate = vi.fn<(event: UrlUpdateEvent) => void>();
  function wrapper({ children }: { readonly children: ReactNode }) {
    return (
      <NuqsTestingAdapter searchParams={searchParams} onUrlUpdate={onUrlUpdate} hasMemory>
        {children}
      </NuqsTestingAdapter>
    );
  }
  const utils = render(
    <EpisodeOverviewCard
      windowStart={WINDOW_START}
      windowEnd={WINDOW_END}
      threshold={0.5}
      enabled
    />,
    { wrapper },
  );
  return { ...utils, onUrlUpdate };
}

function lastUrl(onUrlUpdate: ReturnType<typeof renderCard>["onUrlUpdate"]): URLSearchParams {
  const event = onUrlUpdate.mock.calls.at(-1)?.[0];
  if (event === undefined) throw new Error("no URL update");
  return event.searchParams;
}

/** Let the nuqs update queue flush; only before a negative assertion. */
async function flushUrl(): Promise<void> {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 20));
  });
}

const DAYS = ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-05"];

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

  it("lists the spans of a selected day and shows that UTC day", async () => {
    const { onUrlUpdate } = renderCard({ spans: SPANS });
    expect(screen.queryByTestId("episode-day-list")).toBeNull();

    fireEvent.click(screen.getByTestId("episodes-day-2026-12-02"));
    const items = screen.getAllByTestId("episode-day-item");
    expect(items).toHaveLength(2);
    expect(items[0]?.textContent).toBe("alpha onesensor_a01:00–02:30Real");
    expect(items[1]?.textContent).toBe("beta twosensor_b09:15–10:45False");

    fireEvent.click(screen.getByRole("button", { name: "Show this day" }));
    await waitFor(() => expect(onUrlUpdate).toHaveBeenCalledTimes(1));
    const url = lastUrl(onUrlUpdate);
    expect(url.get("from")).toBe("2026-12-02T00:00:00.000Z");
    expect(url.get("to")).toBe("2026-12-03T00:00:00.000Z");
    expect(url.get("overviewFrom")).toBe(WINDOW_START);
    expect(url.get("overviewTo")).toBe(WINDOW_END);
  });

  it("clears the selected day when the threshold changes", () => {
    const { rerender } = renderCard({ spans: SPANS });
    fireEvent.click(screen.getByTestId("episodes-day-2026-12-04"));
    expect(screen.getAllByTestId("episode-day-item")).toHaveLength(1);

    rerender(
      <EpisodeOverviewCard
        windowStart={WINDOW_START}
        windowEnd={WINDOW_END}
        threshold={0.7}
        enabled
      />,
    );
    expect(screen.queryByTestId("episode-day-list")).toBeNull();
  });

  it("does not revive the selected day when the threshold changes back", () => {
    const { rerender } = renderCard({ spans: SPANS });
    fireEvent.click(screen.getByTestId("episodes-day-2026-12-04"));
    expect(screen.getByTestId("episode-day-list")).toBeTruthy();

    for (const threshold of [0.7, 0.5]) {
      rerender(
        <EpisodeOverviewCard
          windowStart={WINDOW_START}
          windowEnd={WINDOW_END}
          threshold={threshold}
          enabled
        />,
      );
      expect(screen.queryByTestId("episode-day-list")).toBeNull();
    }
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

  it("keeps every day of the period after Show this day (pinned)", async () => {
    const { rerender, onUrlUpdate } = renderCard({ spans: SPANS });
    fireEvent.click(screen.getByTestId("episodes-day-2026-12-03"));
    fireEvent.click(screen.getByTestId("episode-show-day"));
    await waitFor(() => expect(lastUrl(onUrlUpdate).get("from")).toBe("2026-12-03T00:00:00.000Z"));

    // The page window narrows to the day and its readings refetch.
    rerender(
      <EpisodeOverviewCard
        windowStart="2026-12-03T00:00:00Z"
        windowEnd="2026-12-03T23:00:00Z"
        threshold={0.5}
        enabled={false}
      />,
    );
    expect(mocks.spans).toHaveBeenLastCalledWith({
      windowStart: WINDOW_START,
      windowEnd: WINDOW_END,
      threshold: 0.5,
      enabled: false,
    });
    for (const day of DAYS) {
      expect(screen.getByTestId(`episodes-day-${day}`)).toBeTruthy();
    }
    expect(screen.getByTestId("episodes-day-2026-12-03").getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByTestId("episodes-day-2026-12-02").getAttribute("aria-pressed")).toBe(
      "false",
    );
    expect(screen.getByTestId("episode-day-list")).toBeTruthy();
    expect(screen.queryByTestId("episode-overview-loading")).toBeNull();
    expect(screen.queryByTestId("episode-overview-empty")).toBeNull();
    expect(screen.queryByTestId("episode-clear-day")).toBeNull();
    expect(screen.getByTestId("episode-show-period")).toBeTruthy();
  });

  it("selects the URL day when opened with a pin", () => {
    renderCard(
      { spans: SPANS },
      `?from=2026-12-04T00:00:00.000Z&to=2026-12-05T00:00:00.000Z&overviewFrom=${encodeURIComponent(
        WINDOW_START,
      )}&overviewTo=${encodeURIComponent(WINDOW_END)}`,
    );
    expect(screen.getByTestId("episodes-day-2026-12-04").getAttribute("aria-pressed")).toBe("true");
    expect(screen.getAllByTestId("episode-day-item")).toHaveLength(1);

    // Another day can be picked locally while pinned.
    fireEvent.click(screen.getByTestId("episodes-day-2026-12-02"));
    expect(screen.getByTestId("episodes-day-2026-12-02").getAttribute("aria-pressed")).toBe("true");
    expect(screen.getAllByTestId("episode-day-item")).toHaveLength(2);
  });

  it("Show whole period writes the period and removes the pin", async () => {
    const { onUrlUpdate } = renderCard(
      { spans: SPANS },
      `?from=2026-12-04T00:00:00.000Z&to=2026-12-05T00:00:00.000Z&overviewFrom=${encodeURIComponent(
        WINDOW_START,
      )}&overviewTo=${encodeURIComponent(WINDOW_END)}`,
    );
    fireEvent.click(screen.getByTestId("episode-show-period"));
    await waitFor(() => expect(lastUrl(onUrlUpdate).get("from")).toBe("2026-12-01T00:00:00.000Z"));
    const url = lastUrl(onUrlUpdate);
    expect(url.get("to")).toBe("2026-12-05T12:00:00.000Z");
    expect(url.has("overviewFrom")).toBe(false);
    expect(url.has("overviewTo")).toBe(false);
  });

  it("Show whole period after a local pick and Show this day leaves no day selected", async () => {
    const { rerender, onUrlUpdate } = renderCard({ spans: SPANS });
    fireEvent.click(screen.getByTestId("episodes-day-2026-12-03"));
    fireEvent.click(screen.getByTestId("episode-show-day"));
    await waitFor(() => expect(lastUrl(onUrlUpdate).get("from")).toBe("2026-12-03T00:00:00.000Z"));

    // The page window narrows to the pinned day, as AnomaliesView would.
    rerender(
      <EpisodeOverviewCard
        windowStart="2026-12-03T00:00:00Z"
        windowEnd="2026-12-04T00:00:00Z"
        threshold={0.5}
        enabled
      />,
    );
    fireEvent.click(await screen.findByTestId("episode-show-period"));
    await waitFor(() => expect(lastUrl(onUrlUpdate).get("from")).toBe("2026-12-01T00:00:00.000Z"));

    // The page window returns to the period: the pre-pin key is back.
    rerender(
      <EpisodeOverviewCard
        windowStart={WINDOW_START}
        windowEnd={WINDOW_END}
        threshold={0.5}
        enabled
      />,
    );
    await waitFor(() => expect(screen.queryByTestId("episode-day-list")).toBeNull());
    expect(screen.queryByTestId("episode-show-period")).toBeNull();
  });

  it("Clear unselects the day when not pinned", async () => {
    const { onUrlUpdate } = renderCard({ spans: SPANS });
    fireEvent.click(screen.getByTestId("episodes-day-2026-12-02"));
    expect(screen.getByTestId("episode-day-list")).toBeTruthy();
    expect(screen.queryByTestId("episode-show-period")).toBeNull();

    fireEvent.click(screen.getByTestId("episode-clear-day"));
    expect(screen.queryByTestId("episode-day-list")).toBeNull();
    expect(screen.getByTestId("episodes-day-2026-12-02").getAttribute("aria-pressed")).toBe(
      "false",
    );
    await flushUrl();
    expect(onUrlUpdate).not.toHaveBeenCalled();
  });
});

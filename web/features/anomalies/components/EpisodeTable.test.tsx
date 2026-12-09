import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { NuqsTestingAdapter } from "nuqs/adapters/testing";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { AnomalyEpisode } from "@/features/anomalies/api/episodes";
import { EpisodeTable } from "@/features/anomalies/components/EpisodeTable";
import type { AnomalyEpisodesState } from "@/features/anomalies/hooks/useAnomalyEpisodes";

const mocks = vi.hoisted(() => ({ episodes: vi.fn() }));

vi.mock("@/features/anomalies/hooks/useAnomalyEpisodes", () => ({
  useAnomalyEpisodes: mocks.episodes,
}));
vi.mock("@/features/anomalies/hooks/useEpisodeExplanation", () => ({
  useEpisodeExplanation: () => ({ data: null, isLoading: true, isError: false, error: null }),
}));

afterEach(cleanup);

const BASE: AnomalyEpisodesState = {
  episodes: [],
  anomalyCount: null,
  driftInfoItems: [],
  isLoading: false,
  isRefetching: false,
  isError: false,
  error: null,
};

function episode(): AnomalyEpisode {
  return {
    episode_id: "humidity:statistical:drop:2026-01-01T00:00:00Z",
    channel: "humidity",
    detector: "statistical",
    direction: "drop",
    start_ts: "2026-01-01T00:00:00Z",
    end_ts: "2026-01-01T00:45:00Z",
    duration_seconds: 2700,
    sample_count: 10,
    peak_score: 0.85,
    peak_ts: "2026-01-01T00:30:00Z",
    severity: "warning",
    first_value: 32,
    last_value: 30,
    peak_value: 29,
    trend: "worsening",
    movement: "falling",
    slope_per_hour: -2.7,
    affected_sensors: ["humidity"],
    headline: "Unexpected humidity drop",
    is_truncated_start: false,
    is_truncated_end: false,
    samples: [],
    frozen_sample_count: null,
    raw_slot_count: null,
  };
}

function renderTable(state: Partial<AnomalyEpisodesState>, search: string, fallback?: ReactNode) {
  mocks.episodes.mockReturnValue({ ...BASE, ...state });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <NuqsTestingAdapter searchParams={search}>
      <QueryClientProvider client={client}>
        <EpisodeTable
          windowStart="2026-01-01T00:00:00Z"
          windowEnd="2026-01-02T00:00:00Z"
          threshold={0.5}
          anomalyCount={null}
          fallback={fallback}
        />
      </QueryClientProvider>
    </NuqsTestingAdapter>,
  );
}

const OPEN = "?explanation=rec-1&tenant=t&gh=g";

describe("EpisodeTable — explanation panel is independent of the list state", () => {
  beforeEach(() => mocks.episodes.mockReset());

  it("opens the panel while the list is loading", () => {
    renderTable({ isLoading: true }, OPEN);
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
  });

  it("opens the panel on error without a fallback", () => {
    renderTable({ isError: true, error: new Error("boom") }, OPEN);
    expect(screen.getByRole("alert")).toBeTruthy();
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
  });

  it("opens the panel on error with a fallback", () => {
    renderTable({ isError: true, error: new Error("boom") }, OPEN, <p>per-sample</p>);
    expect(screen.getByTestId("episode-fallback")).toBeTruthy();
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
  });

  it("opens the panel for an empty list", () => {
    renderTable({}, OPEN);
    expect(screen.getByText("No anomaly episodes in this window.")).toBeTruthy();
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
  });

  it("opens exactly one panel for a loaded list", () => {
    renderTable({ episodes: [episode()] }, OPEN);
    expect(screen.getByTestId("episode-table").className).toContain("md:pr-[29rem]");
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
  });

  it("renders no dialog without the explanation param", () => {
    renderTable({ episodes: [episode()] }, "?tenant=t&gh=g");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("pads the empty state when the panel is open", () => {
    renderTable({}, OPEN);
    expect(screen.getByTestId("episode-empty").className).toContain("md:pr-[29rem]");
  });

  it("does not pad the empty state without the explanation param", () => {
    renderTable({}, "?tenant=t&gh=g");
    expect(screen.getByTestId("episode-empty").className).not.toContain("md:pr-[29rem]");
  });
});

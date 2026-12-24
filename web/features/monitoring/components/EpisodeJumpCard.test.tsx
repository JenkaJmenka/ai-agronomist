/**
 * The Monitoring "Episode" card: span note, shared evidence and the difference chart. Fetch is
 * mocked by URL; tenant and greenhouse come from the URL through nuqs' testing adapter. Made-up
 * detector id and channel keys only.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { NuqsTestingAdapter } from "nuqs/adapters/testing";
import { afterEach, describe, expect, it, vi } from "vitest";

import { EpisodeJumpCard } from "@/features/monitoring/components/EpisodeJumpCard";

// jsdom has no 2d canvas; the chart's config is EpisodeDifferenceChart.test.tsx's concern.
vi.mock("@/components/charts/UPlotChart", () => ({
  UPlotChart: () => <div data-testid="uplot-chart" />,
}));

const PAIR_EVIDENCE = {
  episode_id: "rec-1",
  available: true,
  reason: null,
  detector_id: "zz_made_up_check",
  channels: ["probe_a", "probe_b"],
  duration_hours: null,
  sample_count: null,
  pair: {
    residual_mean: 2.5,
    clean_band_median: 0.5,
    clean_band_scale: 0.25,
    share_beyond_k: 0.8,
    k: 4,
    window_minutes: 90,
    regime: null,
    season: null,
    calibration: null,
  },
  facts: {},
  residual_description: "probe a − probe b",
  has_difference_view: true,
};

const FACTS_EVIDENCE = {
  episode_id: "rec-1",
  available: true,
  reason: null,
  detector_id: "qq_flatline_probe",
  channels: ["probe_c"],
  duration_hours: 3,
  sample_count: 40,
  pair: null,
  facts: { zeta_level: 21 },
  residual_description: null,
  has_difference_view: false,
};

const SERIES = {
  episode_id: "rec-1",
  available: true,
  reason: null,
  detector_id: "zz_made_up_check",
  channels: ["probe_a", "probe_b"],
  residual_description: "probe a − probe b",
  k: 4,
  window_start: "2026-06-01T00:00:00Z",
  window_end: "2026-06-03T00:00:00Z",
  window_clamped: false,
  downsampled: false,
  band_source: "current_params",
  calibrated_to: null,
  points: [{ ts: "2026-06-02T02:00:00Z", residual: 1, centre: 0, lower: -1, upper: 1 }],
};

const WINDOW_FROM = new Date("2026-06-01T00:00:00.000Z");
const WINDOW_TO = new Date("2026-06-03T00:00:00.000Z");
const BAND: readonly [number, number] = [
  Date.parse("2026-06-02T01:00:00Z") / 1000,
  Date.parse("2026-06-02T05:00:00Z") / 1000,
];

let urls: string[] = [];

function mockFetch(evidence: unknown, series: unknown = SERIES) {
  urls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      urls.push(url);
      if (url.includes("/detector-evidence")) return Response.json(evidence);
      if (url.includes("/detector-series")) return Response.json(series);
      return new Response(null, { status: 500 });
    }),
  );
}

function requests(suffix: string): URL[] {
  return urls.filter((url) => url.includes(`/${suffix}`)).map((url) => new URL(url, "http://x"));
}

function renderCard(episodeId: string | null = "rec-1") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <NuqsTestingAdapter searchParams="?tenant=tenant_t&gh=gh_g">
      <QueryClientProvider client={client}>
        <EpisodeJumpCard
          episodeId={episodeId}
          from="2026-06-02T01:00:00.000Z"
          to="2026-06-02T05:00:00.000Z"
          windowFrom={WINDOW_FROM}
          windowTo={WINDOW_TO}
          band={BAND}
          onClear={() => {}}
        />
      </QueryClientProvider>
    </NuqsTestingAdapter>,
  );
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("EpisodeJumpCard", () => {
  it("shows the evidence and the difference chart for an episode with a difference view", async () => {
    mockFetch(PAIR_EVIDENCE);
    renderCard();
    const card = screen.getByTestId("episode-jump-card");
    expect(card.textContent).toContain("Episode");
    expect(screen.getByTestId("episode-jump-note")).toBeTruthy();
    expect(await screen.findByTestId("evidence-residual-mean")).toBeTruthy();
    expect(await screen.findByTestId("episode-difference-chart")).toBeTruthy();
    expect(screen.getByTestId("difference-band-source")).toBeTruthy();
  });

  it("requests the series with the page window as start and end", async () => {
    mockFetch(PAIR_EVIDENCE);
    renderCard();
    await screen.findByTestId("episode-difference-chart");
    const series = requests("detector-series");
    expect(series).toHaveLength(1);
    expect(series[0]?.pathname).toBe("/api/bff/anomalies/episodes/rec-1/detector-series");
    expect(series[0]?.searchParams.get("start")).toBe(WINDOW_FROM.toISOString());
    expect(series[0]?.searchParams.get("end")).toBe(WINDOW_TO.toISOString());
    expect(series[0]?.searchParams.get("tenant_id")).toBe("tenant_t");
    expect(series[0]?.searchParams.get("greenhouse_id")).toBe("gh_g");
  });

  it("shows the evidence without a chart when the episode has no difference view", async () => {
    mockFetch(FACTS_EVIDENCE);
    renderCard();
    expect(await screen.findByTestId("detector-evidence-facts")).toBeTruthy();
    // Give a wrongly enabled series query the time to fire and render.
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(requests("detector-series")).toHaveLength(0);
    expect(screen.queryByTestId("episode-difference-chart")).toBeNull();
    expect(screen.queryByTestId("difference-loading")).toBeNull();
    expect(screen.queryByTestId("difference-unavailable")).toBeNull();
  });

  it("says why the difference cannot be drawn when the series is unavailable", async () => {
    mockFetch(PAIR_EVIDENCE, { ...SERIES, available: false, reason: "no_readings", points: [] });
    renderCard();
    const unavailable = await screen.findByTestId("difference-unavailable");
    expect(unavailable.textContent).toBe(
      "The difference cannot be drawn for this episode: no readings of the checked sensors are stored in this window.",
    );
    expect(screen.queryByTestId("episode-difference-chart")).toBeNull();
    expect(screen.getByTestId("evidence-residual-mean")).toBeTruthy();
  });

  it("shows only the span note without an episode id", async () => {
    mockFetch(PAIR_EVIDENCE);
    renderCard(null);
    expect(screen.getByTestId("episode-jump-note")).toBeTruthy();
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(screen.queryByTestId("detector-evidence")).toBeNull();
    expect(screen.queryByTestId("episode-difference-chart")).toBeNull();
    expect(urls).toHaveLength(0);
  });

  it("requests the evidence once for the card and its component", async () => {
    mockFetch(PAIR_EVIDENCE);
    renderCard();
    await screen.findByTestId("episode-difference-chart");
    await waitFor(() => expect(requests("detector-series")).toHaveLength(1));
    expect(requests("detector-evidence")).toHaveLength(1);
  });
});

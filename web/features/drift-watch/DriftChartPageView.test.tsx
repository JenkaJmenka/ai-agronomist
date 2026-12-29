import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { NuqsTestingAdapter } from "nuqs/adapters/testing";
import { afterEach, describe, expect, it, vi } from "vitest";

import { DriftChartPageView } from "@/features/drift-watch/DriftChartPageView";
import { DASH, formatTs } from "@/features/drift-watch/lib/driftFormat";

vi.mock("@/lib/useScope", () => ({
  useScope: vi.fn(() => ({ tenant: "tenant_1", gh: "gh_A" })),
}));

vi.mock("@/components/charts/UPlotChart", () => ({ UPlotChart: () => null }));

// jsdom has no app router: useSearchParams returns the URL the test mounted.
const nav = vi.hoisted(() => ({ search: "" }));
vi.mock("next/navigation", () => ({
  useSearchParams: vi.fn(() => new URLSearchParams(nav.search)),
}));

const HOUR = 3_600_000;
const DAY = 24 * HOUR;
const WEEK = 7 * DAY;
const YEAR_END = "2026-11-30T23:00:00Z";
const YEAR_END_MS = Date.parse(YEAR_END);
const YEAR_START_MS = YEAR_END_MS - 52 * WEEK;
const DETECTED = "2026-11-10T08:00:00Z";
const iso = (ms: number) => new Date(ms).toISOString();

const INPUT = {
  input_id: "in_1",
  kind: "paired_probes",
  target_channel: "chan_x",
  status: "armed",
  status_reason: "Calibrated",
  updated_at: "2026-11-30T00:00:00Z",
};

const EPISODE = {
  input_id: "in_1",
  episode_id: "ep_1",
  target_channel: "chan_x",
  direction: "+",
  first_detected_ts: DETECTED,
  last_confirmed_ts: "2026-11-30T20:00:00Z",
  onset_estimate_ts: "2026-11-05T00:00:00Z",
  offset_estimate: 0.42,
  input_status_at_detection: "armed",
  ongoing: true,
  armed: true,
};

/** Six-hourly points over the year; the target drifts up from the onset. */
function yearPoints() {
  const onset = Date.parse("2026-11-05T00:00:00Z");
  const out = [];
  for (let ms = YEAR_START_MS; ms <= YEAR_END_MS; ms += 6 * HOUR) {
    const drift = Math.max(0, (ms - onset) / DAY) * 0.05;
    out.push({ ts: iso(ms), target: 20 + drift, reference: 20, dev: drift, s_pos: 1, s_neg: 0 });
  }
  return out;
}

function seriesPayload(over: Record<string, unknown> = {}) {
  return {
    input_id: "in_1",
    kind: "paired_probes",
    target_channel: "chan_x",
    unit: "u",
    status: "armed",
    alert_state: "enabled",
    min_shift: 0.3,
    alert_floor: 0.5,
    h: 4,
    window_start: iso(YEAR_END_MS - 13 * WEEK),
    window_end: YEAR_END,
    points: yearPoints(),
    episodes: [
      {
        first_detected_ts: DETECTED,
        last_confirmed_ts: "2026-11-30T20:00:00Z",
        direction: "+",
        label: null,
      },
    ],
    replay_mismatch: 0,
    reason: null,
    ...over,
  };
}

interface Fixture {
  readonly inputs?: unknown[];
  readonly episodes?: unknown[];
  readonly series?: unknown;
}

function mount(search: string, fixture: Fixture = {}) {
  const inputs = fixture.inputs ?? [INPUT];
  const episodes = fixture.episodes ?? [EPISODE];
  const series = fixture.series ?? seriesPayload();
  const fetchMock = vi.fn((url: string, _init?: RequestInit) => {
    const path = new URL(String(url), "http://x").pathname;
    const body = path.endsWith("/series") ? series : path.endsWith("/inputs") ? inputs : episodes;
    return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(body) });
  });
  vi.stubGlobal("fetch", fetchMock);
  nav.search = search;
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <NuqsTestingAdapter searchParams={search} hasMemory>
      <QueryClientProvider client={client}>
        <DriftChartPageView />
      </QueryClientProvider>
    </NuqsTestingAdapter>,
  );
  return fetchMock;
}

const EPISODE_LINK = new URLSearchParams({
  tenant: "tenant_1",
  gh: "gh_A",
  input_id: "in_1",
  episode: "2026-11-10T08:00:00+00:00",
  direction: "+",
}).toString();

function seriesCalls(fetchMock: ReturnType<typeof mount>): URL[] {
  return fetchMock.mock.calls
    .map((call) => new URL(String(call[0]), "http://x"))
    .filter((url) => url.pathname.endsWith("/series"));
}

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("DriftChartPageView", () => {
  it("shows the episode title, summary and the K chart for an episode link", async () => {
    mount(EPISODE_LINK);
    expect(await screen.findByTestId("drift-k")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Episode · chan_x ↑");
    expect(screen.getByTestId("chart-summary")).toHaveTextContent(
      `First detected ${formatTs(DETECTED)} · offset +0.420 · ongoing`,
    );
    expect(screen.getByTestId("chart-main")).toBeInTheDocument();
    expect(screen.getByTestId("year-strip")).toBeInTheDocument();
    expect(screen.getByTestId("headline-days")).not.toHaveTextContent(DASH);
    // No review buttons on this page (ADR-117 section 4).
    expect(screen.queryByRole("button", { name: /confirm|false alarm/i })).toBeNull();
  });

  it("shows input mode with dashes for days and speed for an input-only link", async () => {
    mount("tenant=tenant_1&gh=gh_A&input_id=in_1");
    expect(await screen.findByTestId("drift-k")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Input · chan_x");
    expect(screen.queryByTestId("chart-summary")).toBeNull();
    expect(screen.getByTestId("headline-days")).toHaveTextContent(DASH);
    expect(screen.getByTestId("headline-speed")).toHaveTextContent(DASH);
    expect(screen.getByTestId("headline-gap")).not.toHaveTextContent(DASH);
  });

  it("requests 52 weeks anchored on the server window_end, not the browser clock", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2031-06-15T12:00:00Z"));
    const fetchMock = mount(EPISODE_LINK);
    await screen.findByTestId("drift-k");
    const calls = seriesCalls(fetchMock);
    expect(calls).toHaveLength(2);
    // The first request asks the server default, which names the anchor.
    expect(calls[0]?.searchParams.has("end")).toBe(false);
    expect(calls[1]?.searchParams.get("end")).toBe(iso(YEAR_END_MS));
    expect(calls[1]?.searchParams.get("start")).toBe(iso(YEAR_END_MS - 52 * WEEK));
  });

  it("says the episode is no longer available and links back", async () => {
    const fetchMock = mount(EPISODE_LINK, { episodes: [] });
    expect(await screen.findByTestId("chart-missing")).toHaveTextContent(
      "This episode or input is no longer available.",
    );
    const back = screen.getByTestId("chart-back");
    expect(back).toHaveTextContent("Back to Drift Watch");
    expect(new URL(back.getAttribute("href") ?? "", "http://x").pathname).toBe("/drift-watch");
    expect(screen.queryByTestId("drift-k")).toBeNull();
    expect(screen.queryByRole("heading", { level: 1 })).toBeNull();
    expect(seriesCalls(fetchMock)).toHaveLength(0);
  });

  it("shows the series reason instead of charts", async () => {
    mount(EPISODE_LINK, {
      series: seriesPayload({ reason: "Not calibrated yet.", points: [], episodes: [] }),
    });
    expect(await screen.findByTestId("series-reason")).toHaveTextContent("Not calibrated yet.");
    expect(screen.queryByTestId("drift-k")).toBeNull();
    expect(screen.queryByTestId("series-empty")).toBeNull();
  });

  it("links back to the list with the same episode keys", async () => {
    mount(EPISODE_LINK);
    await screen.findByTestId("drift-k");
    const href = screen.getByTestId("chart-back").getAttribute("href") ?? "";
    const url = new URL(href, "http://x");
    expect(url.pathname).toBe("/drift-watch");
    expect(Object.fromEntries(url.searchParams)).toEqual({
      tenant: "tenant_1",
      gh: "gh_A",
      input_id: "in_1",
      episode: "2026-11-10T08:00:00+00:00",
      direction: "+",
    });
  });

  it("says no input is selected when the URL names none", async () => {
    const fetchMock = mount("tenant=tenant_1&gh=gh_A");
    expect(await screen.findByTestId("chart-no-target")).toHaveTextContent("No input selected.");
    const back = screen.getByTestId("chart-back");
    expect(new URL(back.getAttribute("href") ?? "", "http://x").pathname).toBe("/drift-watch");
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(seriesCalls(fetchMock)).toHaveLength(0);
    expect(screen.queryByTestId("drift-k")).toBeNull();
  });

  it("keeps the dashboard keys in the back link", async () => {
    const search = new URLSearchParams(EPISODE_LINK);
    search.set("from", "2026-10-01T00:00:00Z");
    search.set("to", "2026-11-01T00:00:00Z");
    search.set("refresh", "60");
    search.set("chartFrom", "2026-09-01T00:00:00Z");
    search.set("chartTo", "2026-10-15T00:00:00Z");
    search.set("zz_unknown", "1");
    mount(search.toString());
    await screen.findByTestId("drift-k");
    const href = screen.getByTestId("chart-back").getAttribute("href") ?? "";
    const url = new URL(href, "http://x");
    expect(url.pathname).toBe("/drift-watch");
    expect(Object.fromEntries(url.searchParams)).toEqual({
      tenant: "tenant_1",
      gh: "gh_A",
      from: "2026-10-01T00:00:00Z",
      to: "2026-11-01T00:00:00Z",
      refresh: "60",
      input_id: "in_1",
      episode: "2026-11-10T08:00:00+00:00",
      direction: "+",
    });
    for (const dropped of ["chartFrom", "chartTo", "zz_unknown"]) {
      expect(url.searchParams.has(dropped)).toBe(false);
    }
  });
});

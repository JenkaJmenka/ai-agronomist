import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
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

function seriesCalls(fetchMock: {
  readonly mock: { readonly calls: ReadonlyArray<readonly unknown[]> };
}): URL[] {
  return fetchMock.mock.calls
    .map((call) => new URL(String(call[0]), "http://x"))
    .filter((url) => url.pathname.endsWith("/series"));
}

/** A series request held by the mock until the test releases it. */
interface Held {
  readonly url: URL;
  readonly release: () => void;
}

const spanWeeks = (url: URL): number | null => {
  const start = url.searchParams.get("start");
  const end = url.searchParams.get("end");
  return start && end ? (Date.parse(end) - Date.parse(start)) / WEEK : null;
};
/** The year request: start and end 52 weeks apart. */
const isYear = (url: URL) => spanWeeks(url) === 52;
const isDefault = (url: URL) => !url.searchParams.has("start") && !url.searchParams.has("end");

/**
 * Mount with a series mock that answers each request with its own range (window_start/end equal
 * to start/end when sent, else the last 13 weeks), holds the requests `hold` matches until
 * `release` is called, and answers 500 to those `fail` matches. `answerDefault` changes what later
 * default requests (no start, no end) answer; `client` is the page's QueryClient.
 */
function mountHeld(
  search: string,
  hold: (url: URL) => boolean,
  fail: (url: URL) => boolean = () => false,
) {
  const held: Held[] = [];
  let defaultOver: Record<string, unknown> = {};
  const answerDefault = (over: Record<string, unknown>) => {
    defaultOver = over;
  };
  const fetchMock = vi.fn((url: string, _init?: RequestInit) => {
    const parsed = new URL(String(url), "http://x");
    const path = parsed.pathname;
    if (!path.endsWith("/series")) {
      const body = path.endsWith("/inputs") ? [INPUT] : [EPISODE];
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(body) });
    }
    const start = parsed.searchParams.get("start");
    const end = parsed.searchParams.get("end");
    const body =
      start && end
        ? seriesPayload({ window_start: start, window_end: end })
        : seriesPayload(defaultOver);
    const answer = fail(parsed)
      ? { ok: false, status: 500, json: () => Promise.resolve({}) }
      : { ok: true, status: 200, json: () => Promise.resolve(body) };
    if (!hold(parsed)) return Promise.resolve(answer);
    return new Promise((resolve) => {
      held.push({ url: parsed, release: () => resolve(answer) });
    });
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
  const release = async (match: (url: URL) => boolean) => {
    const due = held.filter((h) => match(h.url));
    expect(due.length).toBeGreaterThan(0);
    await act(async () => {
      for (const h of due) h.release();
    });
  };
  return { fetchMock, release, client, answerDefault };
}

/** Let pending promises and effects run, so a request that would follow has been sent. */
const settle = () => act(() => new Promise<void>((resolve) => setTimeout(resolve, 50)));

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
    expect(await screen.findByTestId("year-strip")).toBeInTheDocument();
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

  it("draws the numbers and both charts from the first series while the year is pending", async () => {
    const { fetchMock, release } = mountHeld(EPISODE_LINK, isYear);
    const k = await screen.findByTestId("drift-k");
    expect(screen.getByTestId("headline-gap").textContent).not.toBe(DASH);
    expect(screen.getByTestId("headline-gap")).toHaveTextContent("u");
    expect(screen.getByTestId("chart-main")).toBeInTheDocument();
    expect(screen.getByTestId("chart-score")).toBeInTheDocument();
    expect(k).toHaveAttribute("data-source", "tail");
    expect(screen.getByTestId("year-strip-loading")).toBeInTheDocument();
    expect(screen.queryByTestId("year-window")).toBeNull();
    await waitFor(() => expect(seriesCalls(fetchMock)).toHaveLength(2));
    await settle();
    const calls = seriesCalls(fetchMock);
    expect(calls).toHaveLength(2);
    expect(isDefault(calls[0] as URL)).toBe(true);
    expect(isYear(calls[1] as URL)).toBe(true);

    await release(isYear);
    expect(await screen.findByTestId("year-window")).toBeInTheDocument();
    expect(screen.queryByTestId("year-strip-loading")).toBeNull();
    expect(screen.getByTestId("drift-k")).toHaveAttribute("data-source", "tail");
    expect(screen.getByTestId("chart-main")).toBeInTheDocument();
  });

  it("does not ask for the year before the first series has arrived", async () => {
    const { fetchMock, release } = mountHeld(EPISODE_LINK, isDefault);
    await waitFor(() => expect(seriesCalls(fetchMock)).toHaveLength(1));
    await settle();
    expect(seriesCalls(fetchMock)).toHaveLength(1);
    expect(isDefault(seriesCalls(fetchMock)[0] as URL)).toBe(true);
    expect(screen.getByTestId("series-loading")).toBeInTheDocument();

    await release(isDefault);
    await waitFor(() => expect(seriesCalls(fetchMock)).toHaveLength(2));
    const second = seriesCalls(fetchMock)[1];
    expect(second?.searchParams.get("end")).toBe(iso(YEAR_END_MS));
    expect(second?.searchParams.get("start")).toBe(iso(YEAR_END_MS - 52 * WEEK));
  });

  it("asks for the selected window alone when it is older than the last 13 weeks", async () => {
    const chartFrom = iso(YEAR_END_MS - 30 * WEEK);
    const chartTo = iso(YEAR_END_MS - 27 * WEEK);
    const search = new URLSearchParams(EPISODE_LINK);
    search.set("chartFrom", chartFrom);
    search.set("chartTo", chartTo);
    const { fetchMock, release } = mountHeld(search.toString(), (url) => !isDefault(url));
    await waitFor(() => expect(seriesCalls(fetchMock)).toHaveLength(2));
    await settle();
    const calls = seriesCalls(fetchMock);
    expect(calls).toHaveLength(2);
    expect(calls[1]?.searchParams.get("start")).toBe(chartFrom);
    expect(calls[1]?.searchParams.get("end")).toBe(chartTo);
    expect(calls.some(isYear)).toBe(false);
    expect(screen.getByTestId("headline-gap").textContent).not.toBe(DASH);
    expect(screen.getByTestId("chart-window-loading")).toBeInTheDocument();
    expect(screen.queryByTestId("chart-main")).toBeNull();
    expect(screen.getByTestId("drift-k")).toHaveAttribute("data-source", "none");

    await release((url) => spanWeeks(url) === 3);
    expect(await screen.findByTestId("chart-main")).toBeInTheDocument();
    expect(screen.getByTestId("drift-k")).toHaveAttribute("data-source", "window");
    expect(screen.queryByTestId("chart-window-loading")).toBeNull();
    await waitFor(() => expect(seriesCalls(fetchMock).some(isYear)).toBe(true));

    await release(isYear);
    await waitFor(() =>
      expect(screen.getByTestId("drift-k")).toHaveAttribute("data-source", "year"),
    );
    expect(screen.getByTestId("year-window")).toBeInTheDocument();
  });

  it("keeps the charts and says the year failed when the year request fails", async () => {
    mountHeld(EPISODE_LINK, () => false, isYear);
    const error = await screen.findByTestId("year-strip-error");
    expect(error).toHaveAttribute("role", "alert");
    expect(error).toHaveTextContent("Could not load the full year:");
    expect(error).toHaveTextContent("500");
    expect(screen.getByTestId("chart-main")).toBeInTheDocument();
    expect(screen.getByTestId("drift-k")).toHaveAttribute("data-source", "tail");
    expect(screen.queryByTestId("year-window")).toBeNull();
    expect(screen.queryByTestId("year-strip-loading")).toBeNull();
  });

  it("draws a window that is not hour-aligned from its own request", async () => {
    const search = new URLSearchParams(EPISODE_LINK);
    search.set("chartFrom", iso(YEAR_END_MS - 30 * WEEK + 40 * 60_000));
    search.set("chartTo", iso(YEAR_END_MS - 27 * WEEK + 20 * 60_000));
    const { fetchMock, release } = mountHeld(search.toString(), (url) => !isDefault(url));
    await waitFor(() => expect(seriesCalls(fetchMock)).toHaveLength(2));
    const second = seriesCalls(fetchMock)[1] as URL;
    // Rounded outward: the start down to its hour, the end up to the next.
    expect(second.searchParams.get("start")).toBe(iso(YEAR_END_MS - 30 * WEEK));
    expect(second.searchParams.get("end")).toBe(iso(YEAR_END_MS - 27 * WEEK + HOUR));
    expect(isYear(second)).toBe(false);

    await release((url) => url.searchParams.get("start") === iso(YEAR_END_MS - 30 * WEEK));
    expect(await screen.findByTestId("chart-main")).toBeInTheDocument();
    expect(screen.getByTestId("drift-k")).toHaveAttribute("data-source", "window");
    expect(screen.queryByTestId("chart-window-loading")).toBeNull();
    // The year is still held: the window was drawn from its own request.
    await waitFor(() => expect(seriesCalls(fetchMock).some(isYear)).toBe(true));
    expect(screen.queryByTestId("year-window")).toBeNull();
    expect(screen.getByTestId("drift-k")).toHaveAttribute("data-source", "window");
  });

  it("keeps the loaded year when a refetch of the last 13 weeks moves the end of the data", async () => {
    const { fetchMock, client, answerDefault } = mountHeld(EPISODE_LINK, () => false);
    expect(await screen.findByTestId("year-window")).toBeInTheDocument();
    const laterEnd = iso(YEAR_END_MS + HOUR);
    answerDefault({ window_start: iso(YEAR_END_MS + HOUR - 13 * WEEK), window_end: laterEnd });
    const before = seriesCalls(fetchMock).length;
    await act(async () => {
      await client.refetchQueries({ queryKey: ["drift-watch", "series"] });
    });
    await settle();
    const calls = seriesCalls(fetchMock);
    // The refetch did go out and the tail now ends one hour later.
    expect(calls.length).toBeGreaterThan(before);
    const tail = client
      .getQueriesData<{ window_end: string }>({ queryKey: ["drift-watch", "series"] })
      .map(([, data]) => data?.window_end);
    expect(tail).toContain(laterEnd);

    expect(screen.getByTestId("year-window")).toBeInTheDocument();
    expect(screen.queryByTestId("year-strip-loading")).toBeNull();
    expect(screen.getByTestId("drift-k")).toHaveAttribute("data-source", "tail");
    expect(calls.some((url) => url.searchParams.get("end") === laterEnd)).toBe(false);
    const years = calls.filter(isYear);
    expect(years.length).toBeGreaterThan(0);
    for (const url of years) expect(url.searchParams.get("end")).toBe(iso(YEAR_END_MS));
  });
});

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { NuqsTestingAdapter } from "nuqs/adapters/testing";
import type uPlot from "uplot";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { DriftSeriesCharts } from "@/features/drift-watch/components/DriftSeriesCharts";

type ChartOptions = Omit<uPlot.Options, "width" | "height">;
interface Captured {
  readonly options: ChartOptions;
  readonly data: uPlot.AlignedData;
}
let charts: Captured[] = [];

vi.mock("@/components/charts/UPlotChart", () => ({
  UPlotChart: (props: Captured) => {
    charts.push({ options: props.options, data: props.data });
    return null;
  },
}));

vi.mock("@/lib/useScope", () => ({
  useScope: vi.fn(() => ({ tenant: "tenant_1", gh: "gh_A" })),
}));

const point = (hour: number) => ({
  ts: `2026-10-01T${String(hour).padStart(2, "0")}:00:00Z`,
  target: 20 + hour,
  reference: 19 + hour,
  dev: hour / 10,
  s_pos: hour / 5,
  s_neg: 0,
});

function series(over: Record<string, unknown> = {}) {
  return {
    input_id: "in1",
    kind: "paired_probes",
    target_channel: "temperature",
    unit: "°C",
    status: "armed",
    alert_state: "enabled",
    min_shift: 0.3,
    alert_floor: 0.5,
    h: 4,
    sigma: 0.2,
    window_start: "2026-10-01T00:00:00Z",
    window_end: "2026-10-02T00:00:00Z",
    points: [point(1), point(2), point(3)],
    episodes: [
      {
        first_detected_ts: "2026-10-01T04:00:00Z",
        last_confirmed_ts: "2026-10-01T08:00:00Z",
        direction: "+",
        label: null,
      },
      {
        first_detected_ts: "2026-10-01T10:00:00Z",
        last_confirmed_ts: "2026-10-01T12:00:00Z",
        direction: "-",
        label: "confirmed_drift",
      },
      {
        first_detected_ts: "2026-10-01T14:00:00Z",
        last_confirmed_ts: "2026-10-01T16:00:00Z",
        direction: "+",
        label: "false_alarm",
        suppressed_by: "stuck",
      },
    ],
    replay_mismatch: 0,
    reason: null,
    ...over,
  };
}

/** The part of a fetch Response the series client reads. */
interface MockResponse {
  readonly ok: boolean;
  readonly json: () => Promise<unknown>;
}

let fetchMock: ReturnType<typeof vi.fn<(url: string, init?: RequestInit) => Promise<MockResponse>>>;

function mount(payload: unknown) {
  fetchMock = vi.fn<(url: string, init?: RequestInit) => Promise<MockResponse>>(() =>
    Promise.resolve({ ok: true, json: () => Promise.resolve(payload) }),
  );
  vi.stubGlobal("fetch", fetchMock);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <NuqsTestingAdapter>
        <DriftSeriesCharts inputId="in1" />
      </NuqsTestingAdapter>
    </QueryClientProvider>,
  );
}

/** The charts are mounted directly (the panel mount is the lazy boundary, ADR-088 D9). */
async function open() {
  await waitFor(() => expect(screen.getByTestId("drift-series-panel")).toBeInTheDocument());
}

beforeEach(() => {
  charts = [];
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("DriftSeriesCharts", () => {
  it("anchors longer windows on the server's window_end, not the browser clock", async () => {
    mount(series({ window_start: "2026-10-01T23:00:00Z", window_end: "2026-12-31T23:00:00Z" }));
    // The mounted charts fetch their own default window first; only the explicit call is measured.
    await screen.findByTestId("chart-residual");
    fetchMock.mockClear();
    const { fetchDriftWatchSeries } = await import("@/features/drift-watch/api/driftWatch");
    await fetchDriftWatchSeries({ tenant: "tenant_1", gh: "gh_A", inputId: "in1", weeks: 26 });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    const url = new URL(String(fetchMock.mock.calls[1]?.[0]), "http://x");
    expect(url.searchParams.get("end")).toBe("2026-12-31T23:00:00.000Z");
    expect(url.searchParams.get("start")).toBe("2026-07-02T23:00:00.000Z");
  });

  it("plots the real response window: x data and bands share Date.parse(ts)/1000", async () => {
    const hourly = Array.from({ length: 2184 + 1 }, (_, i) => {
      const ms = Date.parse("2026-10-01T23:00:00Z") + i * 3600_000;
      return {
        ts: new Date(ms).toISOString(),
        target: 20,
        reference: 19,
        dev: 0,
        s_pos: 0,
        s_neg: 0,
      };
    });
    const first = "2026-10-01T23:00:00Z";
    const last = "2026-12-31T23:00:00Z";
    mount(
      series({
        window_start: first,
        window_end: last,
        points: hourly,
        episodes: [
          {
            first_detected_ts: "2026-12-25T11:00:00Z",
            last_confirmed_ts: "2026-12-25T11:00:00Z",
            direction: "+",
            label: null,
          },
        ],
      }),
    );
    await open();
    await screen.findByTestId("chart-residual");
    const residual = charts.slice(-3)[0];
    const x = residual?.data[0] as number[];
    expect(x[0]).toBe(Date.parse(first) / 1000);
    expect(x[x.length - 1]).toBe(Date.parse(last) / 1000);
    const [min, max] = [x[0] as number, x[x.length - 1] as number];
    expect(residual?.options.scales?.x?.range).toBeTypeOf("function");
    const range = residual?.options.scales?.x?.range as () => [number, number];
    expect(range()).toEqual([min, max]);

    const band = screen.getByTestId("episode-band");
    const episodeX = Date.parse("2026-12-25T11:00:00Z") / 1000;
    const left = Number.parseFloat(band.style.left) / 100;
    expect(min + left * (max - min)).toBeCloseTo(episodeX, 0);
    expect(x).toContain(episodeX);
  });

  it("renders one band per episode with a label-based class and suppressed outline", async () => {
    mount(series());
    await open();
    const bands = await screen.findAllByTestId("episode-band");
    expect(bands.map((b) => b.getAttribute("data-label"))).toEqual([
      "unlabelled",
      "confirmed_drift",
      "false_alarm",
    ]);
    expect(bands[0]?.className).toContain("--sev-warning");
    expect(bands[1]?.className).toContain("--sev-ok");
    expect(bands[2]?.className).toContain("--text-muted");
    expect(bands.map((b) => b.getAttribute("data-suppressed"))).toEqual(["false", "false", "true"]);
  });

  it("draws the alert floor and h as dashed constant lines, plus the probe chart", async () => {
    mount(series());
    await open();
    await screen.findByTestId("chart-probes");
    const [residual, stat] = charts.slice(-3);
    const labels = (c?: Captured) => (c?.options.series ?? []).map((s) => s.label);
    expect(labels(residual)).toEqual([undefined, "Deviation", "+ alert floor", "- alert floor"]);
    expect(residual?.data[2]).toEqual([0.5, 0.5, 0.5]);
    expect(residual?.data[3]).toEqual([-0.5, -0.5, -0.5]);
    expect(residual?.options.series?.[2]?.dash).toBeDefined();
    expect(labels(stat)).toContain("Alert threshold (h)");
    expect(stat?.data[3]).toEqual([4, 4, 4]);
    expect(stat?.options.axes?.[1]?.label).toBe("Drift statistic (σ)");
  });

  it("shows the replay mismatch note when replay alarms exist that are not recorded episodes", async () => {
    mount(series({ replay_mismatch: 3 }));
    await open();
    expect(await screen.findByTestId("series-mismatch-note")).toHaveTextContent(
      "Shaded bands are the recorded episodes. The lines are a replay from calibration; replay alarms that are not recorded episodes are hidden (toggle 'Show replay alarms').",
    );
  });

  it("shows the reason instead of charts when there is no calibration", async () => {
    mount(series({ reason: "No calibration yet.", points: [], episodes: [] }));
    await open();
    expect(await screen.findByTestId("series-reason")).toHaveTextContent("No calibration yet.");
    expect(screen.queryByTestId("chart-residual")).not.toBeInTheDocument();
  });
});

describe("DriftSeriesCharts — replay onsets", () => {
  it("episode bands come from stored episodes, not replay_onsets with reason=episode", async () => {
    mount(
      series({
        episodes: [],
        replay_onsets: [{ ts: "2026-10-01T05:00:00Z", direction: "+", reason: "episode" }],
      }),
    );
    await open();
    await screen.findByTestId("chart-residual");
    // No stored episodes → no bands, even though a replay onset with reason=episode exists
    expect(screen.queryAllByTestId("episode-band")).toHaveLength(0);
  });

  it("non-episode replay onsets are hidden by default", async () => {
    mount(
      series({
        replay_onsets: [
          { ts: "2026-10-01T05:00:00Z", direction: "+", reason: "unmatched" },
          { ts: "2026-10-01T07:00:00Z", direction: "-", reason: "in_sample" },
        ],
      }),
    );
    await open();
    await screen.findByTestId("chart-residual");
    // Toggle exists but ticks are not mounted until toggled on
    expect(screen.getByTestId("replay-onsets-toggle")).toHaveAttribute("aria-pressed", "false");
    expect(screen.queryByTestId("replay-onset-ticks")).not.toBeInTheDocument();
  });

  it("clicking the replay-onsets toggle mounts the tick overlay", async () => {
    mount(
      series({
        replay_onsets: [{ ts: "2026-10-01T05:00:00Z", direction: "+", reason: "unmatched" }],
      }),
    );
    await open();
    await screen.findByTestId("chart-residual");
    expect(screen.queryByTestId("replay-onset-ticks")).not.toBeInTheDocument();

    fireEvent.click(screen.getByTestId("replay-onsets-toggle"));

    expect(screen.getByTestId("replay-onset-ticks")).toBeInTheDocument();
    expect(screen.getByTestId("replay-onsets-toggle")).toHaveAttribute("aria-pressed", "true");
  });
});

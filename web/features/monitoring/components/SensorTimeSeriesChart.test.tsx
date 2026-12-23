/**
 * uPlot paints to a canvas and cannot see CSS custom properties, so every
 * colour in the options object has to be a *function* it re-evaluates per
 * draw. A regression to `stroke: channelColor(i)` — the resolved string —
 * freezes the series at whatever theme was active when the memo built, and
 * passes every other gate: biome has no rule for it, `tsc` accepts both arms
 * of uPlot's value-or-accessor union, and `test/e2e/chart-theme.spec.ts`
 * samples only the x-axis strip, whose colours come from
 * `themedAxisDefaults()` and are function-valued by construction.
 *
 * `UPlotChart` is mocked to capture the options object rather than render a
 * canvas: jsdom has no 2d context, and the contract under test is the config,
 * not the paint.
 */

import { render } from "@testing-library/react";
import type uPlot from "uplot";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { clearChartTokenCache } from "@/components/charts/chartTheme";
import type { SensorRow } from "@/features/monitoring/api/readings";
import { SensorTimeSeriesChart } from "@/features/monitoring/components/SensorTimeSeriesChart";

type ChartOptions = Omit<uPlot.Options, "width" | "height">;

let captured: ChartOptions | null = null;
let capturedData: uPlot.AlignedData | null = null;

vi.mock("@/components/charts/UPlotChart", () => ({
  UPlotChart: ({
    options,
    data,
  }: {
    readonly options: ChartOptions;
    readonly data: uPlot.AlignedData;
  }) => {
    captured = options;
    capturedData = data;
    return null;
  },
}));

const ROWS: SensorRow[] = [
  { timestamp: "2026-06-01T00:00:00+00:00", temperature: 21, humidity: 60, anomaly_score: 0.9 },
  { timestamp: "2026-06-01T00:05:00+00:00", temperature: 22, humidity: 61, anomaly_score: 0.9 },
];
const CHANNELS = ["temperature", "humidity"];

/** Probe palettes, not the shipped ones: a fallback must not satisfy these. */
const FIRST_THEME: Record<string, string> = {
  "--chart-1": "#111111",
  "--chart-2": "#222222",
  "--sev-critical": "#333333",
};
const SECOND_THEME: Record<string, string> = {
  "--chart-1": "#aaaaaa",
  "--chart-2": "#bbbbbb",
  "--sev-critical": "#cccccc",
};

function setTokens(values: Record<string, string>): void {
  for (const [property, value] of Object.entries(values)) {
    document.documentElement.style.setProperty(property, value);
  }
  clearChartTokenCache();
}

/** The options object the component handed to uPlot, built under FIRST_THEME. */
function renderChart(): ChartOptions {
  setTokens(FIRST_THEME);
  render(
    <SensorTimeSeriesChart
      rows={ROWS}
      channels={CHANNELS}
      visible={new Set(CHANNELS)}
      threshold={0.5}
      scopeKey="test:acme:gh1"
    />,
  );
  if (captured === null) throw new Error("UPlotChart was never rendered");
  return captured;
}

beforeEach(() => {
  captured = null;
  capturedData = null;
});

afterEach(() => {
  document.documentElement.removeAttribute("style");
  clearChartTokenCache();
});

describe("SensorTimeSeriesChart series strokes", () => {
  it("hands uPlot a function per channel, never a resolved colour", () => {
    const series = renderChart().series;

    // series[0] is the x-axis and carries no stroke.
    expect(series.length).toBe(CHANNELS.length + 1);
    for (const [index, channel] of CHANNELS.entries()) {
      expect(typeof series[index + 1].stroke, channel).toBe("function");
    }
  });

  it("re-resolves each channel stroke after a theme flip", () => {
    const series = renderChart().series;

    // The options object is memoized at chart creation; the theme then flips,
    // and the already-built config must follow it.
    setTokens(SECOND_THEME);

    const strokes = CHANNELS.map((_, index) => series[index + 1].stroke as () => string);
    expect(strokes[0]()).toBe(SECOND_THEME["--chart-1"]);
    expect(strokes[1]()).toBe(SECOND_THEME["--chart-2"]);
  });

  it("repaints the anomaly band in the new theme on the next draw", () => {
    const options = renderChart();
    const drawClear = options.hooks?.drawClear?.[0] as (chart: uPlot) => void;
    expect(typeof drawClear).toBe("function");

    setTokens(SECOND_THEME);

    // Band geometry is computeAnomalyBands' contract (and has its own tests);
    // what matters here is that the fill is read per draw rather than captured
    // when the hook closure was built.
    const ctx = { fillStyle: "", save: () => {}, restore: () => {}, fillRect: () => {} };
    drawClear({
      ctx,
      bbox: { left: 0, top: 0, width: 100, height: 100 },
      valToPos: () => 0,
    } as unknown as uPlot);

    // #cccccc at the band alpha — concrete rgba, because canvas fillStyle does
    // not reliably parse color-mix().
    expect(ctx.fillStyle).toMatch(/^rgba\(204, 204, 204, 0?\.\d+\)$/);
  });
});

// Made-up channel names; every reading scores far below the threshold.
const QUIET_ROWS: SensorRow[] = [
  { timestamp: "2026-06-01T00:00:00+00:00", probe_a: 1, probe_b: 2, anomaly_score: 0.01 },
  { timestamp: "2026-06-01T06:00:00+00:00", probe_a: 1, probe_b: 2, anomaly_score: 0.01 },
];
const FLAGGED_ROWS: SensorRow[] = QUIET_ROWS.map((row) => ({ ...row, anomaly_score: 0.9 }));
const PROBE_CHANNELS = ["probe_a", "probe_b"];
const PROBE_VISIBLE: ReadonlySet<string> = new Set(PROBE_CHANNELS);
const BAND_START = Date.parse("2026-06-01T01:00:00Z") / 1000;
const EPISODE: readonly [number, number] = [BAND_START, BAND_START + 600];
/** Probe colour for --sev-warning, so the episode fill is told from the score band. */
const WARNING_PROBE = "#102030";
const EPISODE_FILL = /^rgba\(16, 32, 48, 0?\.\d+\)$/;

interface FillCall {
  readonly style: string;
  readonly rect: readonly number[];
}

/** Runs the captured drawClear hook against a fake uPlot; returns its fills and strokes. */
function paint(options: ChartOptions): { fills: FillCall[]; strokes: number } {
  const drawClear = options.hooks?.drawClear?.[0] as (chart: uPlot) => void;
  const fills: FillCall[] = [];
  let strokes = 0;
  const ctx = {
    fillStyle: "",
    strokeStyle: "",
    lineWidth: 1,
    save: () => {},
    restore: () => {},
    beginPath: () => {},
    moveTo: () => {},
    lineTo: () => {},
    stroke: () => {
      strokes += 1;
    },
    fillRect: (...rect: number[]) => {
      fills.push({ style: ctx.fillStyle, rect });
    },
  };
  // x maps linearly: BAND_START lands at pixel 100, 1 s per pixel.
  drawClear({
    ctx,
    bbox: { left: 0, top: 10, width: 1000, height: 200 },
    valToPos: (value: number) => value - BAND_START + 100,
  } as unknown as uPlot);
  return { fills, strokes };
}

function renderEpisodeChart(
  rows: SensorRow[],
  extra: { episodeBand?: readonly [number, number] | null; showAnomalyBands?: boolean } = {},
) {
  setTokens({ "--sev-warning": WARNING_PROBE, "--sev-critical": "#cccccc" });
  const utils = render(
    <SensorTimeSeriesChart
      rows={rows}
      channels={PROBE_CHANNELS}
      visible={PROBE_VISIBLE}
      threshold={0.5}
      scopeKey="test:acme:gh1"
      {...extra}
    />,
  );
  if (captured === null) throw new Error("UPlotChart was never rendered");
  return { ...utils, options: captured };
}

describe("SensorTimeSeriesChart episode band", () => {
  it("paints the episode band when no reading is flagged", () => {
    const { options } = renderEpisodeChart(QUIET_ROWS, { episodeBand: EPISODE });
    const { fills, strokes } = paint(options);
    expect(fills).toHaveLength(1);
    expect(fills[0].rect).toEqual([100, 10, 600, 200]);
    expect(fills[0].style).toMatch(EPISODE_FILL);
    expect(strokes).toBe(1);
  });

  it("paints the episode band when score bands are switched off", () => {
    const { options } = renderEpisodeChart(FLAGGED_ROWS, {
      episodeBand: EPISODE,
      showAnomalyBands: false,
    });
    const { fills } = paint(options);
    // Score bands are off, so the only fill is the episode span.
    expect(fills).toHaveLength(1);
    expect(fills[0].rect).toEqual([100, 10, 600, 200]);
    expect(fills[0].style).toMatch(EPISODE_FILL);
  });

  it("paints no episode band without the prop", () => {
    const { options } = renderEpisodeChart(FLAGGED_ROWS);
    const { fills, strokes } = paint(options);
    // Control: the flagged rows still paint their score band.
    expect(fills.length).toBeGreaterThan(0);
    for (const fill of fills) expect(fill.style).not.toMatch(EPISODE_FILL);
    expect(strokes).toBe(0);
  });

  it("marks the chart wrapper when an episode band is set", () => {
    const { container, rerender } = renderEpisodeChart(QUIET_ROWS, { episodeBand: EPISODE });
    expect(container.querySelector('[data-episode-band="true"]')).not.toBeNull();
    const before = capturedData;
    const optionsBefore = captured;

    rerender(
      <SensorTimeSeriesChart
        rows={QUIET_ROWS}
        channels={PROBE_CHANNELS}
        visible={PROBE_VISIBLE}
        threshold={0.5}
        scopeKey="test:acme:gh1"
        episodeBand={null}
      />,
    );
    expect(container.querySelector("[data-episode-band]")).toBeNull();
    // Clearing the band hands the chart new data (a repaint), not new options.
    expect(capturedData).not.toBe(before);
    expect(captured).toBe(optionsBefore);
  });
});

/**
 * `UPlotChart` is mocked to capture the options and data (as in SensorTimeSeriesChart.test.tsx):
 * jsdom has no 2d canvas, and the contract under test is the config and the draw hook.
 * Made-up channel keys and detector id only.
 */

import { cleanup, render, screen } from "@testing-library/react";
import type uPlot from "uplot";
import { afterEach, describe, expect, it, vi } from "vitest";

import { clearChartTokenCache } from "@/components/charts/chartTheme";
import type { DetectorSeries } from "@/features/anomalies/api/detectorEvidence";
import { EpisodeDifferenceChart } from "@/features/monitoring/components/EpisodeDifferenceChart";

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

const SERIES: DetectorSeries = {
  episode_id: "rec-9",
  available: true,
  reason: null,
  detector_id: "zz_made_up_check",
  channels: ["probe_a", "probe_b"],
  residual_description: "probe a − probe b",
  k: 4,
  onset_ts: "2026-06-02T01:00:00Z",
  detected_ts: "2026-06-02T01:30:00Z",
  end_ts: "2026-06-02T03:00:00Z",
  is_ongoing: false,
  window_start: "2026-06-02T00:00:00Z",
  window_end: "2026-06-02T04:00:00Z",
  window_clamped: false,
  downsampled: false,
  band_source: "current_params",
  calibrated_to: "2026-05-30T00:00:00Z",
  points: [
    { ts: "2026-06-02T00:00:00Z", residual: 0.1, centre: 0, lower: -1, upper: 1 },
    { ts: "2026-06-02T02:00:00Z", residual: 3.2, centre: 0.1, lower: -0.9, upper: 1.1 },
  ],
};

const EPISODE: readonly [number, number] = [
  Date.parse("2026-06-02T01:00:00Z") / 1000,
  Date.parse("2026-06-02T03:00:00Z") / 1000,
];

/** Probe palettes, not the shipped ones: a fallback must not satisfy these. */
function setTokens(values: Record<string, string>): void {
  for (const [property, value] of Object.entries(values)) {
    document.documentElement.style.setProperty(property, value);
  }
  clearChartTokenCache();
}

function renderChart(series: DetectorSeries = SERIES, band: typeof EPISODE | null = EPISODE) {
  setTokens({ "--chart-1": "#111111", "--chart-8": "#222222", "--sev-warning": "#333333" });
  const view = render(<EpisodeDifferenceChart series={series} episodeBand={band} />);
  if (captured === null || capturedData === null) throw new Error("UPlotChart was never rendered");
  return { view, options: captured as ChartOptions, data: capturedData as uPlot.AlignedData };
}

type Stroke = () => string;

function strokeOf(options: ChartOptions, index: number): Stroke {
  const stroke = options.series[index]?.stroke;
  expect(typeof stroke, `series ${index} stroke is a function`).toBe("function");
  return stroke as Stroke;
}

afterEach(() => {
  cleanup();
  captured = null;
  capturedData = null;
  document.documentElement.removeAttribute("style");
  clearChartTokenCache();
});

describe("EpisodeDifferenceChart", () => {
  it("draws residual, centre and the two band lines with theme functions", () => {
    const { options, data } = renderChart();
    expect(options.series).toHaveLength(5);
    expect(data).toHaveLength(5);
    expect(data[1]).toEqual([0.1, 3.2]);
    expect(data[2]).toEqual([0, 0.1]);
    expect(data[3]).toEqual([-1, -0.9]);
    expect(data[4]).toEqual([1, 1.1]);

    expect(strokeOf(options, 1)()).toBe("#111111");
    expect(options.series[1]?.dash).toBeUndefined();
    expect(strokeOf(options, 2)()).toBe("#222222");
    expect(options.series[2]?.dash).toEqual([6, 4]);
    expect(strokeOf(options, 3)()).toBe("#222222");
    expect(strokeOf(options, 4)()).toBe("#222222");
    for (const index of [1, 2, 3, 4]) expect(options.series[index]?.spanGaps).toBe(false);

    // A theme flip repaints: the same functions now return the new palette.
    setTokens({ "--chart-1": "#aaaaaa", "--chart-8": "#bbbbbb" });
    expect(strokeOf(options, 1)()).toBe("#aaaaaa");
    expect(strokeOf(options, 2)()).toBe("#bbbbbb");

    const range = options.scales?.x?.range;
    expect(typeof range).toBe("function");
    const fixed = (range as (u: uPlot, min: number, max: number) => [number, number])(
      {} as uPlot,
      0,
      1,
    );
    expect(fixed).toEqual([
      Date.parse("2026-06-02T00:00:00Z") / 1000,
      Date.parse("2026-06-02T04:00:00Z") / 1000,
    ]);
  });

  it("fills the region between the band lines", () => {
    const { options } = renderChart();
    expect(options.bands).toHaveLength(1);
    const band = options.bands?.[0];
    if (band === undefined) throw new Error("no band");
    expect([...band.series].sort()).toEqual([3, 4]);
    expect(typeof band.fill).toBe("function");
    const fill = (band.fill as (u: uPlot, i: number) => string)({} as uPlot, 4);
    // The chart-8 probe at low alpha, as a concrete canvas colour.
    expect(fill).toMatch(/^#222222[0-9a-f]{2}$/);
    expect(fill).not.toBe("#222222ff");
  });

  it("paints the episode span with the shared band function", () => {
    const { options } = renderChart();
    const drawClear = options.hooks?.drawClear?.[0] as (chart: uPlot) => void;
    expect(typeof drawClear).toBe("function");
    const fills: { style: string; rect: number[] }[] = [];
    const ctx = {
      fillStyle: "",
      strokeStyle: "",
      lineWidth: 1,
      save: () => {},
      restore: () => {},
      beginPath: () => {},
      moveTo: () => {},
      lineTo: () => {},
      stroke: () => {},
      fillRect(...rect: number[]) {
        fills.push({ style: this.fillStyle, rect });
      },
    };
    // x in seconds maps 1:1 to pixels plus 0 offset over a wide plot box.
    drawClear({
      ctx,
      bbox: { left: 0, top: 10, width: 2e10, height: 100 },
      valToPos: (value: number) => value,
    } as unknown as uPlot);
    expect(fills).toHaveLength(1);
    expect(fills[0]?.rect).toEqual([EPISODE[0], 10, EPISODE[1] - EPISODE[0], 100]);
    // drawEpisodeBand's fill: the sev-warning probe at low alpha.
    expect(fills[0]?.style).toContain("51, 51, 51");
  });

  it("says that the band is from the current calibration", () => {
    renderChart();
    const note = screen.getByTestId("difference-band-source");
    expect(note.textContent).toContain("Band from the current calibration");
    expect(note.textContent).toContain("2026-05-30");
    expect(screen.getByTestId("difference-description").textContent).toBe("probe a − probe b");
    expect(screen.getByTestId("difference-legend").textContent).toContain("Clean band (k = 4)");
    const wrapper = screen.getByTestId("episode-difference-chart");
    expect(wrapper.getAttribute("role")).toBe("img");
    expect(wrapper.getAttribute("aria-label")).toBe(
      "Difference of the checked sensors with its clean band",
    );
  });

  it("notes a shortened window and thinned data only when flagged", () => {
    const { view } = renderChart();
    expect(screen.queryByTestId("difference-clamped")).toBeNull();
    expect(screen.queryByTestId("difference-downsampled")).toBeNull();
    view.unmount();

    renderChart({ ...SERIES, window_clamped: true, downsampled: true });
    expect(screen.getByTestId("difference-clamped").textContent).toBe(
      "The window was shortened around the episode.",
    );
    expect(screen.getByTestId("difference-downsampled").textContent).toBe("Thinned for display.");
  });
});

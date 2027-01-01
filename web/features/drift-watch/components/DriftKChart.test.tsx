import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { parseAsString, useQueryStates } from "nuqs";
import { NuqsTestingAdapter, type OnUrlUpdateFunction } from "nuqs/adapters/testing";
import type { ReactNode } from "react";
import type uPlot from "uplot";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { chartTokens } from "@/components/charts/chartTheme";
import type {
  DriftSeries,
  DriftSeriesEpisode,
  DriftWatchEpisode,
} from "@/features/drift-watch/api/driftWatch";
import { DriftKChart, type RibbonHref } from "@/features/drift-watch/components/DriftKChart";
import { CHART_WINDOW_KEYS } from "@/features/drift-watch/lib/driftChartWindow";
import { axisTickValues, formatDate, formatTs } from "@/features/drift-watch/lib/driftFormat";
import { episodeKey } from "@/features/drift-watch/lib/driftSeries";
import { LABEL_OFFSET_PX, PLOT_RIGHT_PX } from "@/features/drift-watch/lib/plotGeometry";

type ChartOptions = Omit<uPlot.Options, "width" | "height">;
interface Captured {
  readonly options: ChartOptions;
  readonly data: uPlot.AlignedData;
  readonly height?: number;
}
let charts: Captured[] = [];

vi.mock("@/components/charts/UPlotChart", () => ({
  UPlotChart: (props: Captured) => {
    charts.push({ options: props.options, data: props.data, height: props.height });
    return null;
  },
}));

const MAIN_HEIGHT = 360;
const SCORE_HEIGHT = 132;
const lastChart = (height: number): Captured | undefined =>
  charts.filter((c) => c.height === height).at(-1);

const HOUR = 3_600_000;
const DAY = 24 * HOUR;
const YEAR_FROM = Date.parse("2025-12-01T00:00:00Z");
const YEAR_TO = YEAR_FROM + 364 * DAY;
const ONSET = YEAR_TO - 20 * DAY;
/** The default window: 3 days before the page episode's start, 21 days long (ADR-117 A1). */
const DEFAULT_FROM = ONSET - 3 * DAY;
const DEFAULT_TO = DEFAULT_FROM + 21 * DAY;
const iso = (ms: number) => new Date(ms).toISOString();
const INPUT = "in_1";
const CHANNEL = "chan_x";

/** Six-hourly points; the target drifts up 0.1 per day from ONSET, the reference stays at 20. */
function points(withScore = true) {
  const out = [];
  for (let ms = YEAR_FROM, i = 0; ms <= YEAR_TO; ms += 6 * HOUR, i += 1) {
    const drift = Math.max(0, (ms - ONSET) / DAY) * 0.1;
    out.push({
      ts: iso(ms),
      target: 20 + drift,
      reference: 20,
      dev: drift,
      s_pos: withScore ? i % 3 : null,
      s_neg: withScore ? 5 + (i % 2) : null,
    });
  }
  return out;
}

const OPEN_DETECTED = iso(ONSET + 5 * DAY);
const OTHER_DETECTED = iso(YEAR_TO - 22 * DAY);
const EPISODES: DriftSeriesEpisode[] = [
  // The page's episode: open, not labelled, downward.
  {
    first_detected_ts: OPEN_DETECTED,
    onset_ts: iso(ONSET),
    last_confirmed_ts: iso(YEAR_TO),
    direction: "-",
    label: null,
  },
  // Another one inside the default 3-week window, before the page's episode.
  {
    first_detected_ts: OTHER_DETECTED,
    onset_ts: iso(YEAR_TO - 22.5 * DAY),
    last_confirmed_ts: iso(YEAR_TO - 21 * DAY),
    direction: "+",
    label: "confirmed_drift",
  },
  // Outside the window, at the start of the year.
  {
    first_detected_ts: iso(YEAR_FROM + 10 * DAY),
    onset_ts: iso(YEAR_FROM + 9 * DAY),
    last_confirmed_ts: iso(YEAR_FROM + 12 * DAY),
    direction: "+",
    label: "false_alarm",
  },
];

function series(over: Partial<DriftSeries> = {}): DriftSeries {
  return {
    input_id: INPUT,
    kind: "paired_probes",
    target_channel: CHANNEL,
    unit: "u",
    status: "armed",
    alert_state: "enabled",
    min_shift: 0.3,
    alert_floor: 0.5,
    h: 4,
    sigma: 0.2,
    window_start: iso(YEAR_FROM),
    window_end: iso(YEAR_TO),
    points: points(),
    episodes: EPISODES,
    replay_mismatch: 0,
    reason: null,
    ...over,
  };
}

const PAGE_EPISODE: DriftWatchEpisode = {
  input_id: INPUT,
  episode_id: "ep_1",
  target_channel: CHANNEL,
  direction: "-",
  first_detected_ts: OPEN_DETECTED,
  last_confirmed_ts: iso(YEAR_TO),
  onset_estimate_ts: iso(ONSET),
  input_status_at_detection: "armed",
  ongoing: true,
  armed: true,
};
const HIGHLIGHT = episodeKey(INPUT, "-", OPEN_DETECTED);

let fetchSpy: ReturnType<typeof vi.fn>;

interface MountExtras {
  /** Rendered beside the chart, inside the same URL adapter. */
  readonly children?: ReactNode;
  readonly onUrlUpdate?: OnUrlUpdateFunction;
  /** The page URL's query at mount. */
  readonly searchParams?: Record<string, string>;
}

function mount(
  s: DriftSeries = series(),
  episode: DriftWatchEpisode | null = PAGE_EPISODE,
  ribbonHref?: RibbonHref,
  extras: MountExtras = {},
) {
  render(
    <NuqsTestingAdapter
      hasMemory
      onUrlUpdate={extras.onUrlUpdate}
      searchParams={extras.searchParams}
    >
      {extras.children}
      <DriftKChart
        inputId={INPUT}
        series={s}
        episode={episode}
        highlightKey={episode ? HIGHLIGHT : null}
        ribbonHref={ribbonHref}
      />
    </NuqsTestingAdapter>,
  );
}

const labels = (c?: Captured) => (c?.options.series ?? []).map((s) => s.label);
/** Call an option that the component sets as a function; fails the test when it is not one. */
function call<T>(fn: unknown): T {
  expect(fn).toBeTypeOf("function");
  return (fn as () => T)();
}
const xRangeOf = (c?: Captured) => call<[number, number]>(c?.options.scales?.x?.range);
const strokeOf = (c: Captured | undefined, i: number) =>
  call<string>(c?.options.series?.[i]?.stroke);

/** Plot rectangles the fake draws report, and the fake y scales: main (25 - v) * 30, score (10 - v) * 5. */
const MAIN_RECT = { left: 64, top: 30, width: 800, height: 300 };
const SCORE_RECT = { left: 64, top: 30, width: 800, height: 52 };

/** Run each chart's draw hook with a fake plot, as uPlot does after a draw. */
function drawBoth() {
  const fake = (
    c: Captured | undefined,
    rect: typeof MAIN_RECT,
    valToPos: (v: number) => number,
  ) => {
    const draw = c?.options.hooks?.draw?.[0] as (u: uPlot) => void;
    act(() => draw({ bbox: rect, data: c?.data ?? [], valToPos } as unknown as uPlot));
  };
  fake(lastChart(MAIN_HEIGHT), MAIN_RECT, (v) => (25 - v) * 30);
  fake(lastChart(SCORE_HEIGHT), SCORE_RECT, (v) => (10 - v) * 5);
}

/** The fixture with a daily swing of amplitude 1 on target, reference and dev. */
function swingSeries(over: Partial<DriftSeries> = {}): DriftSeries {
  const pts = points().map((p) => {
    const swing = Math.sin((Date.parse(p.ts) / DAY) * 2 * Math.PI);
    return { ...p, target: p.target + swing, reference: 20 + swing, dev: p.dev + swing };
  });
  return series({ points: pts, ...over });
}

/** The raw points of a series with fromMs <= ts <= toMs. */
const rawIn = (s: DriftSeries, fromMs: number, toMs: number) =>
  s.points.filter((p) => Date.parse(p.ts) >= fromMs && Date.parse(p.ts) <= toMs) as ReturnType<
    typeof points
  >;

/**
 * jsdom has no PointerEvent, so testing-library would fire a bare Event and drop `clientX`.
 * A MouseEvent subclass with `pointerId` is enough for the year strip's handlers.
 */
class TestPointerEvent extends MouseEvent {
  readonly pointerId: number;
  constructor(type: string, init: MouseEventInit & { pointerId?: number } = {}) {
    super(type, init);
    this.pointerId = init.pointerId ?? 1;
  }
}
const hadPointerEvent = "PointerEvent" in window;
/** 2 px per day of the 364-day year. */
const STRIP_WIDTH_PX = 728;
const PX_PER_DAY = 2;

beforeAll(() => {
  if (!hadPointerEvent) window.PointerEvent = TestPointerEvent as unknown as typeof PointerEvent;
});
afterAll(() => {
  if (!hadPointerEvent) Reflect.deleteProperty(window, "PointerEvent");
});

/** Give the year strip a width, so a pointer drag maps pixels to days. */
const stripHasWidth = () =>
  vi
    .spyOn(HTMLElement.prototype, "getBoundingClientRect")
    .mockReturnValue(new DOMRect(0, 0, STRIP_WIDTH_PX, 48));

/** Writes the chart window keys through nuqs, as a back/forward or a link would, not the strip. */
function UrlWindowWriter({ fromMs, toMs }: { readonly fromMs: number; readonly toMs: number }) {
  const [, setUrl] = useQueryStates({
    [CHART_WINDOW_KEYS.from]: parseAsString,
    [CHART_WINDOW_KEYS.to]: parseAsString,
  });
  return (
    <button
      type="button"
      data-testid="url-window-writer"
      onClick={() =>
        void setUrl({ [CHART_WINDOW_KEYS.from]: iso(fromMs), [CHART_WINDOW_KEYS.to]: iso(toMs) })
      }
    />
  );
}

beforeEach(() => {
  charts = [];
  fetchSpy = vi.fn();
  vi.stubGlobal("fetch", fetchSpy);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("DriftKChart", () => {
  it("draws target and reference with the gap filled and no legend for a paired input", () => {
    mount();
    expect(screen.getByTestId("chart-main")).toHaveAttribute("data-mode", "paired");
    const main = lastChart(MAIN_HEIGHT);
    expect(labels(main)).toEqual([undefined, "target", "reference"]);
    expect(strokeOf(main, 1)).toBe(chartTokens().chart1);
    expect(strokeOf(main, 2)).toBe(chartTokens().chart2);
    expect(main?.options.series?.[1]?.dash).toBeUndefined();
    expect(main?.options.series?.[2]?.dash).toBeDefined();
    const bands = main?.options.bands ?? [];
    expect(bands.map((b) => b.series)).toEqual([
      [1, 2],
      [2, 1],
    ]);
    for (const band of bands) {
      expect(call<string>(band.fill)).toBe(chartTokens().gapFill);
    }
    // Window data: the default window, target column then reference column.
    const x = (main?.data[0] ?? []) as number[];
    expect(x[x.length - 1]).toBe(DEFAULT_TO / 1000);
    expect(x[0]).toBeGreaterThanOrEqual(DEFAULT_FROM / 1000);
    expect(((main?.data[1] ?? []) as number[]).at(-1)).toBeCloseTo(21.8, 6);
    expect(((main?.data[2] ?? []) as number[]).at(-1)).toBe(20);
    expect(main?.options.legend?.show).toBe(false);
    expect(screen.queryByTestId("chart-legend")).not.toBeInTheDocument();
    expect(screen.getByRole("img", { name: /chan_x in u: target and reference/ })).toBeTruthy();
  });

  it("fills the gap of the main chart with the gap fill token", () => {
    mount();
    const bands = lastChart(MAIN_HEIGHT)?.options.bands ?? [];
    expect(bands).toHaveLength(2);
    expect(chartTokens().gapFill).not.toBe(chartTokens().episodeBand);
    for (const band of bands) {
      expect(typeof band.fill).toBe("function");
      expect(call<string>(band.fill)).toBe(chartTokens().gapFill);
      expect(call<string>(band.fill)).not.toBe(chartTokens().episodeBand);
    }
  });

  it("draws the deviation with zero line and alert floors for a non-paired input", () => {
    mount(series({ kind: "virtual_sensor" }));
    expect(screen.getByTestId("chart-main")).toHaveAttribute("data-mode", "deviation");
    const main = lastChart(MAIN_HEIGHT);
    expect(labels(main)).toEqual([
      undefined,
      "deviation",
      "normal",
      "+ alert floor",
      "- alert floor",
    ]);
    const n = ((main?.data[0] ?? []) as number[]).length;
    expect(main?.data[2]).toEqual(new Array(n).fill(0));
    expect(main?.data[3]).toEqual(new Array(n).fill(0.5));
    expect(main?.data[4]).toEqual(new Array(n).fill(-0.5));
    expect(strokeOf(main, 1)).toBe(chartTokens().chart1);
    expect(strokeOf(main, 2)).toBe(chartTokens().grid);
    expect(strokeOf(main, 3)).toBe(chartTokens().chart3);
    expect(main?.options.series?.[3]?.dash).toBeDefined();
    expect(main?.options.series?.[4]?.dash).toBeDefined();
    expect((main?.options.bands ?? []).map((b) => b.series)).toEqual([
      [1, 2],
      [2, 1],
    ]);
    expect(screen.getByRole("img", { name: /deviation from normal/ })).toBeTruthy();
  });

  it("labels the lines next to them in the line colour tokens", () => {
    mount();
    const found = screen.getAllByTestId("line-label");
    const byText = Object.fromEntries(found.map((el) => [el.textContent, el]));
    expect(Object.keys(byText)).toEqual(["chan_x (target)", "reference", "alert threshold"]);
    expect(byText["chan_x (target)"]?.style.color).toBe("var(--chart-1)");
    expect(byText.reference?.style.color).toBe("var(--chart-2)");
    expect(byText["alert threshold"]?.style.color).toBe("var(--chart-3)");

    // After a draw, each label sits at its line's last value, in the gutter right of the plot.
    const main = lastChart(MAIN_HEIGHT);
    const draw = main?.options.hooks?.draw?.[0] as (u: uPlot) => void;
    const fakePlot = {
      bbox: { left: 80, top: 22, width: 800, height: 300 },
      data: main?.data ?? [],
      valToPos: (v: number) => (25 - v) * 30,
    } as unknown as uPlot;
    act(() => draw(fakePlot));
    const target = screen.getByText("chan_x (target)");
    const reference = screen.getByText("reference");
    expect(target.style.top).toBe(`${22 + (25 - 21.8) * 30}px`);
    expect(reference.style.top).toBe(`${22 + (25 - 20) * 30}px`);
    expect(target.style.left).toBe(`${80 + 800 + 8}px`);
  });

  it("shows one ribbon per stored episode in the window and names the open episode ongoing", () => {
    const href = vi.fn<RibbonHref>((ep) => `/drift-watch/chart?episode=${ep.first_detected_ts}`);
    mount(series(), PAGE_EPISODE, href);
    const ribbons = screen.getAllByTestId("episode-ribbon");
    expect(ribbons).toHaveLength(2);
    const open = ribbons.find((r) => r.getAttribute("data-highlighted") === "true");
    const other = ribbons.find((r) => r.getAttribute("data-highlighted") === "false");
    expect(open).toHaveAttribute("data-label", "unlabelled");
    expect(open).toHaveTextContent("Episode · ongoing");
    expect(open?.tagName).toBe("DIV");
    expect(other).toHaveAttribute("data-label", "confirmed_drift");
    expect(other).toHaveAttribute("data-suppressed", "false");
    expect(other?.tagName).toBe("A");
    expect(other).toHaveAttribute("href", `/drift-watch/chart?episode=${OTHER_DETECTED}`);
    expect(other).toHaveAttribute("aria-label", expect.stringMatching(/upward.*confirmed drift/));
    expect(href).toHaveBeenCalledWith(
      expect.objectContaining({ first_detected_ts: OTHER_DETECTED }),
      { fromMs: DEFAULT_FROM, toMs: DEFAULT_TO },
    );
  });

  it("draws the score of the episode direction with the threshold and a dot at detection", () => {
    mount();
    const score = lastChart(SCORE_HEIGHT);
    const main = lastChart(MAIN_HEIGHT);
    const x = (score?.data[0] ?? []) as number[];
    expect(x).toEqual(main?.data[0]);
    // A downward episode: the s_neg column (5 or 6), never s_pos (0..2).
    const values = (score?.data[1] ?? []) as number[];
    expect(values.length).toBe(x.length);
    expect(values.every((v) => v === 5 || v === 6)).toBe(true);
    expect(labels(score)).toEqual([undefined, "drift score", "alert threshold", "detected"]);
    expect(score?.data[2]).toEqual(new Array(x.length).fill(4));
    expect(score?.options.series?.[2]?.dash).toBeDefined();
    const dots = (score?.data[3] ?? []) as (number | null)[];
    const at = x.indexOf(Date.parse(OPEN_DETECTED) / 1000);
    const atOther = x.indexOf(Date.parse(OTHER_DETECTED) / 1000);
    expect(dots[at]).toBe(4);
    expect(dots[atOther]).toBe(4);
    expect(dots.filter((d) => d !== null)).toHaveLength(2);
    const dotSeries = score?.options.series?.[3];
    expect(call<unknown>(dotSeries?.paths)).toBeNull();
    expect(dotSeries?.points?.show).toBe(true);
    expect(screen.getByTestId("chart-score")).toHaveTextContent(
      "Drift score (alert when above the line)",
    );
    expect(screen.getByTestId("score-detected")).toHaveTextContent(
      `detected ${formatTs(OPEN_DETECTED)}`,
    );
  });

  it("says there is no drift score and gives the main chart the time axis when no statistic is finite", () => {
    mount(series({ kind: "derived", points: points(false) }));
    expect(screen.getByTestId("score-none")).toHaveTextContent("No drift score for this input.");
    expect(screen.queryByTestId("chart-score")).not.toBeInTheDocument();
    expect(lastChart(SCORE_HEIGHT)).toBeUndefined();
    expect(lastChart(MAIN_HEIGHT)?.options.axes?.[0]?.show).toBe(true);
  });

  it("shows gap, days and speed, and dashes without an episode", () => {
    mount();
    const gap = screen.getByTestId("headline-gap");
    expect(gap).toHaveTextContent("+2.0 u");
    expect(gap.className).toContain("text-sev-critical");
    expect(screen.getByTestId("headline-gap-caption").textContent).toBe(
      `gap at end of data, ${formatDate(YEAR_TO)} (target vs reference)`,
    );
    expect(screen.getByTestId("headline-days")).toHaveTextContent("20 days");
    expect(screen.getByText("since drift started")).toBeInTheDocument();
    expect(screen.getByTestId("headline-speed").textContent).toBe("+0.1 u/day");
    expect(screen.getByText("speed of drift")).toBeInTheDocument();
    cleanup();

    mount(series(), null);
    expect(screen.getByTestId("headline-gap")).toHaveTextContent("+2.0 u");
    expect(screen.getByTestId("headline-days")).toHaveTextContent("—");
    expect(screen.getByTestId("headline-speed")).toHaveTextContent("—");
  });

  it("dates the gap by the last reading, not by the end of the series window", () => {
    const windowEnd = YEAR_TO + 3 * DAY;
    mount(series({ window_end: iso(windowEnd) }));
    const caption = screen.getByTestId("headline-gap-caption").textContent ?? "";
    expect(formatDate(YEAR_TO)).not.toBe(formatDate(windowEnd));
    expect(caption).toContain(formatDate(YEAR_TO));
    expect(caption).not.toContain(formatDate(Date.parse(iso(windowEnd))));
  });

  it("says the gap is later than the chart when the default window ends before the end of the data", () => {
    const onset = YEAR_TO - 26 * DAY;
    const episode: DriftWatchEpisode = {
      ...PAGE_EPISODE,
      first_detected_ts: iso(onset + DAY),
      onset_estimate_ts: iso(onset),
    };
    mount(series(), episode);
    const endMs = xRangeOf(lastChart(MAIN_HEIGHT))[1] * 1000;
    expect(endMs).toBe(onset + 18 * DAY);
    expect(endMs).toBeLessThan(YEAR_TO);
    expect(screen.getByTestId("headline-gap-caption").textContent).toContain(formatDate(YEAR_TO));
    const later = screen.getByTestId("headline-gap-later");
    expect(later.textContent).toBe(`later than the chart below, which ends ${formatTs(endMs)}`);
    cleanup();

    // A window of the last 21 days up to the end of the year holds the end of the data.
    mount(series(), episode, undefined, {
      searchParams: {
        [CHART_WINDOW_KEYS.from]: iso(YEAR_TO - 21 * DAY),
        [CHART_WINDOW_KEYS.to]: iso(YEAR_TO),
      },
    });
    expect(xRangeOf(lastChart(MAIN_HEIGHT))).toEqual([(YEAR_TO - 21 * DAY) / 1000, YEAR_TO / 1000]);
    expect(screen.getByTestId("headline-gap-caption").textContent).toContain(formatDate(YEAR_TO));
    expect(screen.queryByTestId("headline-gap-later")).not.toBeInTheDocument();
  });

  it("gives both charts the same x range and moves them together when the window moves, without a request", async () => {
    mount();
    const before = xRangeOf(lastChart(MAIN_HEIGHT));
    expect(xRangeOf(lastChart(SCORE_HEIGHT))).toEqual(before);
    expect(before).toEqual([DEFAULT_FROM / 1000, DEFAULT_TO / 1000]);
    expect(lastChart(MAIN_HEIGHT)?.options.cursor?.sync?.key).toBe(
      lastChart(SCORE_HEIGHT)?.options.cursor?.sync?.key,
    );

    fireEvent.keyDown(screen.getByTestId("year-handle-to"), { key: "ArrowLeft" });

    await waitFor(() => {
      expect(xRangeOf(lastChart(MAIN_HEIGHT))).not.toEqual(before);
    });
    const main = lastChart(MAIN_HEIGHT);
    const score = lastChart(SCORE_HEIGHT);
    const after = xRangeOf(main);
    expect(after).toEqual([before[0], before[1] - DAY / 1000]);
    expect(xRangeOf(score)).toEqual(after);
    // Both draw the same slice of the series: the shown window, not the year.
    expect(score?.data[0]).toEqual(main?.data[0]);
    expect(((score?.data[0] ?? []) as number[]).at(-1)).toBeLessThanOrEqual(after[1]);
    expect(((score?.data[0] ?? []) as number[])[0]).toBeGreaterThanOrEqual(after[0]);
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("notes replay alarms that are not recorded episodes", () => {
    mount();
    expect(screen.queryByTestId("series-mismatch-note")).not.toBeInTheDocument();
    cleanup();
    mount(series({ replay_mismatch: 3 }));
    expect(screen.getByTestId("series-mismatch-note")).toHaveTextContent(
      "The lines are a replay from calibration. Replay alarms that are not recorded episodes are not shown.",
    );
  });

  it("gives both y axes the one dot-decimal tick formatter", () => {
    mount();
    const main = lastChart(MAIN_HEIGHT);
    const score = lastChart(SCORE_HEIGHT);
    expect(main?.options.axes?.[1]?.values).toBe(axisTickValues);
    expect(score?.options.axes?.[1]?.values).toBe(axisTickValues);
  });

  it("shows the year strip when the year arrives without new chart options", () => {
    // The page's first paint: the last 13 weeks hold the default window; the year is pending.
    const tailFrom = YEAR_TO - 13 * 7 * DAY;
    const tail = series({
      window_start: iso(tailFrom),
      points: rawIn(series(), tailFrom, YEAR_TO),
    });
    const bounds = { fromMs: YEAR_FROM, toMs: YEAR_TO };
    const page = (year: DriftSeries | null) => (
      <NuqsTestingAdapter hasMemory>
        <DriftKChart
          inputId={INPUT}
          series={tail}
          episode={PAGE_EPISODE}
          highlightKey={HIGHLIGHT}
          yearBounds={bounds}
          year={year}
        />
      </NuqsTestingAdapter>
    );
    const { rerender } = render(page(null));
    expect(screen.getByTestId("year-strip-loading")).toBeInTheDocument();
    expect(screen.queryByTestId("year-strip")).toBeNull();
    expect(screen.getByTestId("drift-k")).toHaveAttribute("data-source", "tail");
    const mainOptions = lastChart(MAIN_HEIGHT)?.options;
    const scoreOptions = lastChart(SCORE_HEIGHT)?.options;
    expect(mainOptions).toBeDefined();
    expect(scoreOptions).toBeDefined();
    const seen = charts.length;

    rerender(page(series()));
    expect(screen.getByTestId("year-strip")).toBeInTheDocument();
    expect(screen.queryByTestId("year-strip-loading")).toBeNull();
    expect(screen.getByTestId("year-window")).toBeInTheDocument();
    // The charts were drawn again with the same options objects: only data may change (DK-6 M1).
    expect(charts.length).toBeGreaterThan(seen);
    expect(lastChart(MAIN_HEIGHT)?.options).toBe(mainOptions);
    expect(lastChart(SCORE_HEIGHT)?.options).toBe(scoreOptions);
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("draws the time axis labels once", () => {
    mount();
    const sets = [lastChart(MAIN_HEIGHT), lastChart(SCORE_HEIGHT)];
    expect(sets.every((c) => c !== undefined)).toBe(true);
    const visible = sets.filter((c) => c?.options.axes?.[0]?.show !== false);
    expect(visible).toHaveLength(1);
    expect(visible[0]).toBe(lastChart(SCORE_HEIGHT));
  });

  it("keeps the same options object on both charts while the window is dragged", () => {
    stripHasWidth();
    mount();
    const main0 = lastChart(MAIN_HEIGHT);
    const score0 = lastChart(SCORE_HEIGHT);
    const mainOptions = main0?.options;
    const scoreOptions = score0?.options;
    expect(mainOptions).toBeDefined();
    expect(scoreOptions).toBeDefined();
    const rangeBefore = [...xRangeOf(main0)];
    const xBefore = main0?.data[0];
    const seen = charts.length;

    const box = screen.getByTestId("year-window");
    fireEvent.pointerDown(box, { clientX: 400, pointerId: 1 });
    fireEvent.pointerMove(box, { clientX: 400 - 10 * PX_PER_DAY, pointerId: 1 });
    fireEvent.pointerMove(box, { clientX: 400 - 20 * PX_PER_DAY, pointerId: 1 });

    const during = charts.slice(seen);
    const mains = during.filter((c) => c.height === MAIN_HEIGHT);
    const scores = during.filter((c) => c.height === SCORE_HEIGHT);
    expect(mains.length).toBeGreaterThanOrEqual(2);
    expect(scores.length).toBeGreaterThanOrEqual(2);
    for (const c of mains) expect(c.options).toBe(mainOptions);
    for (const c of scores) expect(c.options).toBe(scoreOptions);

    const main = lastChart(MAIN_HEIGHT);
    const score = lastChart(SCORE_HEIGHT);
    expect(main?.data[0]).not.toEqual(xBefore);
    expect(score?.data[0]).toEqual(main?.data[0]);
    const rangeAfter = xRangeOf(main);
    expect(rangeAfter).not.toEqual(rangeBefore);
    expect(rangeAfter).toEqual([rangeBefore[0] - 20 * 86_400, rangeBefore[1] - 20 * 86_400]);
    expect(xRangeOf(score)).toEqual(rangeAfter);
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("keeps the same options object when the labelled alert floor changes side", () => {
    stripHasWidth();
    // The deviation is above zero until 30 days before the year's end, below it after.
    const flip = YEAR_TO - 30 * DAY;
    const pts = points().map((p) => ({ ...p, dev: Date.parse(p.ts) < flip ? 1 : -1 }));
    mount(series({ kind: "virtual_sensor", points: pts }), null);
    const floorLabel = () => screen.getByText("alert floor");
    // The default window ends at the year's end, below zero: the lower floor carries the label.
    expect(floorLabel()).toHaveAttribute("data-series", "4");
    const options = lastChart(MAIN_HEIGHT)?.options;
    const seen = charts.length;

    // 40 days back: the window now ends above zero.
    const box = screen.getByTestId("year-window");
    fireEvent.pointerDown(box, { clientX: 400, pointerId: 1 });
    fireEvent.pointerMove(box, { clientX: 400 - 40 * PX_PER_DAY, pointerId: 1 });
    expect(floorLabel()).toHaveAttribute("data-series", "3");

    const mains = charts.slice(seen).filter((c) => c.height === MAIN_HEIGHT);
    expect(mains.length).toBeGreaterThanOrEqual(1);
    for (const c of mains) expect(c.options).toBe(options);
  });

  it("falls back to the URL window after a cancelled drag", async () => {
    stripHasWidth();
    const onUrlUpdate = vi.fn<OnUrlUpdateFunction>();
    const linked = { fromMs: YEAR_FROM + 100 * DAY, toMs: YEAR_FROM + 140 * DAY };
    mount(series(), PAGE_EPISODE, undefined, {
      children: <UrlWindowWriter {...linked} />,
      onUrlUpdate,
    });
    const urlWindow = [DEFAULT_FROM / 1000, DEFAULT_TO / 1000];
    expect(xRangeOf(lastChart(MAIN_HEIGHT))).toEqual(urlWindow);

    const box = screen.getByTestId("year-window");
    fireEvent.pointerDown(box, { clientX: 400, pointerId: 1 });
    fireEvent.pointerMove(box, { clientX: 400 - 10 * PX_PER_DAY, pointerId: 1 });
    const moved = [urlWindow[0] - 10 * 86_400, urlWindow[1] - 10 * 86_400];
    expect(xRangeOf(lastChart(MAIN_HEIGHT))).toEqual(moved);
    expect(xRangeOf(lastChart(SCORE_HEIGHT))).toEqual(moved);

    fireEvent.pointerCancel(box, { pointerId: 1 });
    expect(xRangeOf(lastChart(MAIN_HEIGHT))).toEqual(urlWindow);
    expect(xRangeOf(lastChart(SCORE_HEIGHT))).toEqual(urlWindow);
    // Give a throttled URL write the time to land: none may come from the drag.
    await new Promise((resolve) => setTimeout(resolve, 100));
    expect(onUrlUpdate).not.toHaveBeenCalled();

    // The URL changes without the strip (back/forward, a link): both charts follow it.
    fireEvent.click(screen.getByTestId("url-window-writer"));
    await waitFor(() => expect(onUrlUpdate).toHaveBeenCalled());
    const written = onUrlUpdate.mock.calls.at(-1)?.[0].searchParams;
    expect(written?.get(CHART_WINDOW_KEYS.from)).toBe(iso(linked.fromMs));
    const expected = [linked.fromMs / 1000, linked.toMs / 1000];
    await waitFor(() => expect(xRangeOf(lastChart(MAIN_HEIGHT))).toEqual(expected));
    expect(xRangeOf(lastChart(SCORE_HEIGHT))).toEqual(expected);
  });

  it("titles each y axis horizontally outside uPlot: the unit on the main chart and σ on the score strip", () => {
    mount();
    for (const c of [lastChart(MAIN_HEIGHT), lastChart(SCORE_HEIGHT)]) {
      expect(c?.options.axes?.[1]).toBeDefined();
      expect(c?.options.axes?.[1]?.label).toBeUndefined();
      expect(c?.options.axes?.[1]?.labelSize).toBeUndefined();
    }
    // Not rendered before the first draw.
    expect(screen.queryAllByTestId("y-title")).toHaveLength(0);
    drawBoth();
    const mainTitles = within(screen.getByTestId("chart-main")).getAllByTestId("y-title");
    const scoreTitles = within(screen.getByTestId("chart-score")).getAllByTestId("y-title");
    expect(mainTitles).toHaveLength(1);
    expect(scoreTitles).toHaveLength(1);
    expect(mainTitles[0].textContent).toBe("u");
    expect(scoreTitles[0].textContent).toBe("σ");
    for (const [title, rect] of [
      [mainTitles[0], MAIN_RECT],
      [scoreTitles[0], SCORE_RECT],
    ] as const) {
      // Right-aligned with the tick values, its bottom edge at least 8 px above the plot.
      expect(title.className).toContain("text-right");
      expect(title.className).toContain("text-xs");
      expect(title.style.width).toBe(`${rect.left - LABEL_OFFSET_PX}px`);
      const top = Number.parseFloat(title.style.top);
      const lineHeight = Number.parseFloat(title.style.lineHeight);
      expect(top + lineHeight).toBeLessThanOrEqual(rect.top - 8);
      expect(top).toBeGreaterThanOrEqual(0);
      expect(title.style.transform).toBe("");
    }
    cleanup();

    mount(series({ unit: "" }));
    drawBoth();
    expect(within(screen.getByTestId("chart-main")).queryAllByTestId("y-title")).toHaveLength(0);
    expect(within(screen.getByTestId("chart-score")).getAllByTestId("y-title")).toHaveLength(1);
  });

  it("puts the line labels in the right gutter outside the plot", () => {
    mount();
    expect(lastChart(MAIN_HEIGHT)?.options.padding?.[1]).toBe(PLOT_RIGHT_PX);
    expect(lastChart(SCORE_HEIGHT)?.options.padding?.[1]).toBe(PLOT_RIGHT_PX);
    drawBoth();
    const mainLabels = within(screen.getByTestId("chart-main")).getAllByTestId("line-label");
    const scoreLabels = within(screen.getByTestId("chart-score")).getAllByTestId("line-label");
    expect(mainLabels.map((l) => l.textContent)).toEqual(["chan_x (target)", "reference"]);
    expect(scoreLabels.map((l) => l.textContent)).toEqual(["alert threshold"]);
    for (const [labelEls, rect] of [
      [mainLabels, MAIN_RECT],
      [scoreLabels, SCORE_RECT],
    ] as const) {
      for (const el of labelEls) {
        expect(el.style.left).toBe(`${rect.left + rect.width + LABEL_OFFSET_PX}px`);
        expect(el.style.right).toBe("");
        expect(el.style.transform).toBe("translateY(-50%)");
        expect(el.style.maxWidth).toBe(`${PLOT_RIGHT_PX - 2 * LABEL_OFFSET_PX}px`);
        expect(el.className).toContain("text-ellipsis");
        expect(el.getAttribute("title")).toBe(el.textContent);
      }
    }
    // The threshold label sits at the height of its line (h = 4), no longer lifted above it.
    expect(scoreLabels[0].style.top).toBe(`${SCORE_RECT.top + (10 - 4) * 5}px`);
  });

  it("draws the raw lines for a window of 3 weeks or less and the 24 h mean for a longer one", async () => {
    const s = swingSeries();
    const wide = { fromMs: YEAR_FROM + 100 * DAY, toMs: YEAR_FROM + 142 * DAY };
    mount(s, PAGE_EPISODE, undefined, { children: <UrlWindowWriter {...wide} /> });
    const chart = screen.getByTestId("chart-main");
    expect(chart).toHaveAttribute("data-resolution", "raw");
    expect(screen.queryByTestId("main-resolution")).not.toBeInTheDocument();
    const inDefault = rawIn(s, DEFAULT_FROM, DEFAULT_TO);
    expect(inDefault.length).toBeGreaterThan(80);
    expect(lastChart(MAIN_HEIGHT)?.data[1]).toEqual(inDefault.map((p) => p.target));
    // A downward episode: the score is the raw s_neg of the window.
    expect(lastChart(SCORE_HEIGHT)?.data[1]).toEqual(inDefault.map((p) => p.s_neg));
    const options = lastChart(MAIN_HEIGHT)?.options;
    expect(options).toBeDefined();

    fireEvent.click(screen.getByTestId("url-window-writer"));
    await waitFor(() => expect(chart).toHaveAttribute("data-resolution", "mean24h"));
    expect(screen.getByTestId("main-resolution")).toHaveTextContent(
      "Lines show the 24 h mean. Narrow the window to 3 weeks or less to see the hourly readings.",
    );
    const main = lastChart(MAIN_HEIGHT);
    const inWide = rawIn(s, wide.fromMs, wide.toMs);
    expect(main?.data[0]).toEqual(inWide.map((p) => Date.parse(p.ts) / 1000));
    const reference = (main?.data[2] ?? []) as (number | null)[];
    expect(reference).toHaveLength(inWide.length);
    expect(reference.every((v) => typeof v === "number")).toBe(true);
    const refs = reference as number[];
    expect(Math.max(...refs) - Math.min(...refs)).toBeLessThan(1e-6);
    // The raw reference swings by 2 over the same window.
    const rawRefs = inWide.map((p) => p.reference);
    expect(Math.max(...rawRefs) - Math.min(...rawRefs)).toBeGreaterThan(1.9);
    expect(main?.options).toBe(options);
    expect(lastChart(SCORE_HEIGHT)?.data[1]).toEqual(inWide.map((p) => p.s_neg));
  });

  it("keeps raw lines in deviation mode at any window width", async () => {
    const s = swingSeries({ kind: "virtual_sensor" });
    const wide = { fromMs: YEAR_FROM + 100 * DAY, toMs: YEAR_FROM + 142 * DAY };
    mount(s, null, undefined, { children: <UrlWindowWriter {...wide} /> });
    fireEvent.click(screen.getByTestId("url-window-writer"));
    await waitFor(() =>
      expect(xRangeOf(lastChart(MAIN_HEIGHT))).toEqual([wide.fromMs / 1000, wide.toMs / 1000]),
    );
    expect(screen.getByTestId("chart-main")).toHaveAttribute("data-mode", "deviation");
    expect(screen.getByTestId("chart-main")).toHaveAttribute("data-resolution", "raw");
    expect(screen.queryByTestId("main-resolution")).not.toBeInTheDocument();
    const inWide = rawIn(s, wide.fromMs, wide.toMs);
    expect(lastChart(MAIN_HEIGHT)?.data[1]).toEqual(inWide.map((p) => p.dev));
  });
});

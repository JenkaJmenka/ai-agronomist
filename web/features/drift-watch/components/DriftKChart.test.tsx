import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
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
import { formatTs } from "@/features/drift-watch/lib/driftFormat";
import { episodeKey } from "@/features/drift-watch/lib/driftSeries";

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
const SCORE_HEIGHT = 110;
const lastChart = (height: number): Captured | undefined =>
  charts.filter((c) => c.height === height).at(-1);

const HOUR = 3_600_000;
const DAY = 24 * HOUR;
const YEAR_FROM = Date.parse("2025-12-01T00:00:00Z");
const YEAR_TO = YEAR_FROM + 364 * DAY;
const ONSET = YEAR_TO - 20 * DAY;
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
const OTHER_DETECTED = iso(YEAR_TO - 60 * DAY);
const EPISODES: DriftSeriesEpisode[] = [
  // The page's episode: open, not labelled, downward.
  {
    first_detected_ts: OPEN_DETECTED,
    onset_ts: iso(ONSET),
    last_confirmed_ts: iso(YEAR_TO),
    direction: "-",
    label: null,
  },
  // Another one inside the default 13-week window.
  {
    first_detected_ts: OTHER_DETECTED,
    onset_ts: iso(YEAR_TO - 62 * DAY),
    last_confirmed_ts: iso(YEAR_TO - 55 * DAY),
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
}

function mount(
  s: DriftSeries = series(),
  episode: DriftWatchEpisode | null = PAGE_EPISODE,
  ribbonHref?: RibbonHref,
  extras: MountExtras = {},
) {
  render(
    <NuqsTestingAdapter hasMemory onUrlUpdate={extras.onUrlUpdate}>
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
      expect(call<string>(band.fill)).toBe(chartTokens().episodeBand);
    }
    // Window data: the last 13 weeks, target column then reference column.
    const x = (main?.data[0] ?? []) as number[];
    expect(x[x.length - 1]).toBe(YEAR_TO / 1000);
    expect(x[0]).toBeGreaterThanOrEqual((YEAR_TO - 91 * DAY) / 1000);
    expect(((main?.data[1] ?? []) as number[]).at(-1)).toBeCloseTo(22, 6);
    expect(((main?.data[2] ?? []) as number[]).at(-1)).toBe(20);
    expect(main?.options.legend?.show).toBe(false);
    expect(screen.queryByTestId("chart-legend")).not.toBeInTheDocument();
    expect(screen.getByRole("img", { name: /chan_x in u: target and reference/ })).toBeTruthy();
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

    // After a draw, each label sits at its line's last value, at the right edge of the plot.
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
    expect(target.style.top).toBe(`${22 + (25 - 22) * 30}px`);
    expect(reference.style.top).toBe(`${22 + (25 - 20) * 30}px`);
    expect(target.style.left).toBe(`${80 + 800 - 4}px`);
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
      { fromMs: YEAR_TO - 91 * DAY, toMs: YEAR_TO },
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
    expect(screen.getByText("gap now (target vs reference)")).toBeInTheDocument();
    expect(screen.getByTestId("headline-days")).toHaveTextContent("20 days");
    expect(screen.getByText("since drift started")).toBeInTheDocument();
    expect(screen.getByTestId("headline-speed")).toHaveTextContent("+0.1 u/day");
    expect(screen.getByText("speed of drift")).toBeInTheDocument();
    cleanup();

    mount(series(), null);
    expect(screen.getByTestId("headline-gap")).toHaveTextContent("+2.0 u");
    expect(screen.getByTestId("headline-days")).toHaveTextContent("—");
    expect(screen.getByTestId("headline-speed")).toHaveTextContent("—");
  });

  it("gives both charts the same x range and moves them together when the window moves, without a request", async () => {
    mount();
    const before = xRangeOf(lastChart(MAIN_HEIGHT));
    expect(xRangeOf(lastChart(SCORE_HEIGHT))).toEqual(before);
    expect(before).toEqual([(YEAR_TO - 91 * DAY) / 1000, YEAR_TO / 1000]);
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
    const urlWindow = [(YEAR_TO - 91 * DAY) / 1000, YEAR_TO / 1000];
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

  it("labels the score axis in sigma", () => {
    mount();
    expect(lastChart(SCORE_HEIGHT)?.options.axes?.[1]?.label).toBe("σ");
  });
});

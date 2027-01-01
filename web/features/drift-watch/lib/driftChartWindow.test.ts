import { describe, expect, it } from "vitest";

import {
  CHART_WINDOW_KEYS,
  type ChartWindow,
  chartResolution,
  clampWindow,
  DAY_MS,
  DEFAULT_LEAD_MS,
  DEFAULT_WINDOW_MS,
  defaultWindow,
  HOUR_MS,
  MIN_WINDOW_MS,
  moveWindow,
  parseWindow,
  RAW_MAX_WINDOW_MS,
  resizeWindow,
  resolveWindow,
  toIsoHour,
  windowFractions,
} from "@/features/drift-watch/lib/driftChartWindow";

const Y0 = Date.parse("2026-01-01T00:00:00Z");
const YEAR: ChartWindow = { fromMs: Y0, toMs: Y0 + 364 * DAY_MS };
const WEEK = 7 * DAY_MS;
const iso = (ms: number) => new Date(ms).toISOString();
const span = (w: ChartWindow) => w.toMs - w.fromMs;

describe("drift chart window", () => {
  it("falls back to the last 3 weeks when the URL has no window and there is no episode", () => {
    expect(DEFAULT_WINDOW_MS).toBe(21 * DAY_MS);
    expect(CHART_WINDOW_KEYS).toEqual({ from: "chartFrom", to: "chartTo" });
    const last = { fromMs: YEAR.toMs - 21 * DAY_MS, toMs: YEAR.toMs };
    expect(resolveWindow(null, null, YEAR, null)).toEqual(last);
    expect(resolveWindow(undefined, "", YEAR, undefined)).toEqual(last);
    expect(defaultWindow(YEAR, Number.NaN)).toEqual(last);
    expect(defaultWindow(YEAR, Number.POSITIVE_INFINITY)).toEqual(last);
    // A year shorter than 3 weeks: the whole year.
    const short = { fromMs: Y0, toMs: Y0 + 10 * DAY_MS };
    expect(defaultWindow(short, null)).toEqual(short);
  });

  it("starts the default window 3 days before the episode start and clamps it to the year", () => {
    expect(DEFAULT_LEAD_MS).toBe(3 * DAY_MS);
    // Mid-year: 3 days before the start, 21 days long.
    const mid = Y0 + 100 * DAY_MS;
    const midWindow = { fromMs: mid - 3 * DAY_MS, toMs: mid + 18 * DAY_MS };
    expect(defaultWindow(YEAR, mid)).toEqual(midWindow);
    expect(resolveWindow(null, null, YEAR, mid)).toEqual(midWindow);
    // In the last 10 days of the year: shifted back to end at the year's end, span kept.
    const late = YEAR.toMs - 5 * DAY_MS;
    expect(defaultWindow(YEAR, late)).toEqual({
      fromMs: YEAR.toMs - 21 * DAY_MS,
      toMs: YEAR.toMs,
    });
    // 18 days before the end the window just fits: not shifted.
    const fits = YEAR.toMs - 18 * DAY_MS;
    expect(defaultWindow(YEAR, fits)).toEqual({ fromMs: fits - 3 * DAY_MS, toMs: YEAR.toMs });
    // In the first 2 days: starts at the year's start, span kept.
    expect(defaultWindow(YEAR, Y0 + DAY_MS)).toEqual({ fromMs: Y0, toMs: Y0 + 21 * DAY_MS });
  });

  it("draws raw lines up to 3 weeks and the 24 h mean above", () => {
    expect(RAW_MAX_WINDOW_MS).toBe(21 * DAY_MS);
    const from = Y0 + 50 * DAY_MS;
    expect(chartResolution({ fromMs: from, toMs: from + MIN_WINDOW_MS })).toBe("raw");
    expect(chartResolution({ fromMs: from, toMs: from + 21 * DAY_MS })).toBe("raw");
    expect(chartResolution({ fromMs: from, toMs: from + 21 * DAY_MS + HOUR_MS })).toBe("mean24h");
    expect(chartResolution({ fromMs: from, toMs: from + 6 * WEEK })).toBe("mean24h");
  });

  it("rejects an unparseable, reversed or out-of-year window", () => {
    const a = Y0 + 50 * DAY_MS;
    const b = Y0 + 80 * DAY_MS;
    expect(parseWindow(iso(a), iso(b))).toEqual({ fromMs: a, toMs: b });
    expect(parseWindow("not-a-date", iso(b))).toBeNull();
    expect(parseWindow(iso(a), "garbage")).toBeNull();
    expect(parseWindow(iso(b), iso(a))).toBeNull();
    expect(parseWindow(iso(a), iso(a))).toBeNull();
    expect(parseWindow(null, iso(b))).toBeNull();

    const fallback = defaultWindow(YEAR, null);
    // A valid in-year window is used as it is...
    expect(resolveWindow(iso(a), iso(b), YEAR, null)).toEqual({ fromMs: a, toMs: b });
    // ...the rejected ones fall back.
    expect(resolveWindow("not-a-date", iso(b), YEAR, null)).toEqual(fallback);
    expect(resolveWindow(iso(b), iso(a), YEAR, null)).toEqual(fallback);
    const before = Y0 - 100 * DAY_MS;
    expect(resolveWindow(iso(before), iso(before + 30 * DAY_MS), YEAR, null)).toEqual(fallback);
    const after = YEAR.toMs + DAY_MS;
    expect(resolveWindow(iso(after), iso(after + 30 * DAY_MS), YEAR, null)).toEqual(fallback);
  });

  it("clamps a window to 7 days at least and the year at most", () => {
    expect(MIN_WINDOW_MS).toBe(WEEK);
    const from = Y0 + 20 * DAY_MS;
    expect(clampWindow({ fromMs: from, toMs: from + 2 * DAY_MS }, YEAR)).toEqual({
      fromMs: from,
      toMs: from + WEEK,
    });
    expect(clampWindow({ fromMs: Y0 - 400 * DAY_MS, toMs: Y0 + 400 * DAY_MS }, YEAR)).toEqual(YEAR);
    // Hanging over the year's end: shifted back, span kept.
    expect(clampWindow({ fromMs: YEAR.toMs - DAY_MS, toMs: YEAR.toMs + 9 * DAY_MS }, YEAR)).toEqual(
      { fromMs: YEAR.toMs - 10 * DAY_MS, toMs: YEAR.toMs },
    );
    // A year shorter than 7 days gives the year.
    const tiny = { fromMs: Y0, toMs: Y0 + 3 * DAY_MS };
    expect(clampWindow({ fromMs: Y0, toMs: Y0 + HOUR_MS }, tiny)).toEqual(tiny);
  });

  it("moves the window without changing its span and stops at the year edges", () => {
    const win = { fromMs: Y0 + 100 * DAY_MS, toMs: Y0 + 130 * DAY_MS };
    expect(moveWindow(win, 10 * DAY_MS, YEAR)).toEqual({
      fromMs: Y0 + 110 * DAY_MS,
      toMs: Y0 + 140 * DAY_MS,
    });
    const late = moveWindow(win, 1000 * DAY_MS, YEAR);
    expect(late).toEqual({ fromMs: YEAR.toMs - 30 * DAY_MS, toMs: YEAR.toMs });
    const early = moveWindow(win, -1000 * DAY_MS, YEAR);
    expect(early).toEqual({ fromMs: Y0, toMs: Y0 + 30 * DAY_MS });
    expect(span(late)).toBe(span(win));
    expect(span(early)).toBe(span(win));

    const f = windowFractions(late, YEAR);
    expect(f.left).toBeCloseTo(334 / 364, 10);
    expect(f.width).toBeCloseTo(30 / 364, 10);
  });

  it("resizes one edge and never goes below 7 days", () => {
    const from = Y0 + 100 * DAY_MS;
    const win = { fromMs: from, toMs: from + 10 * DAY_MS };
    expect(resizeWindow(win, "to", 2 * DAY_MS, YEAR)).toEqual({
      fromMs: from,
      toMs: from + 12 * DAY_MS,
    });
    expect(resizeWindow(win, "from", -DAY_MS, YEAR)).toEqual({
      fromMs: from - DAY_MS,
      toMs: win.toMs,
    });
    // Shrinking stops at 7 days; the other edge stays.
    expect(resizeWindow(win, "to", -30 * DAY_MS, YEAR)).toEqual({
      fromMs: from,
      toMs: from + WEEK,
    });
    expect(resizeWindow(win, "from", 30 * DAY_MS, YEAR)).toEqual({
      fromMs: win.toMs - WEEK,
      toMs: win.toMs,
    });
    // Growing stops at the year's edges.
    expect(resizeWindow(win, "from", -1000 * DAY_MS, YEAR)).toEqual({
      fromMs: Y0,
      toMs: win.toMs,
    });
    expect(resizeWindow(win, "to", 1000 * DAY_MS, YEAR)).toEqual({
      fromMs: from,
      toMs: YEAR.toMs,
    });
  });

  it("rounds written instants to whole hours", () => {
    expect(toIsoHour(Y0 + 29 * 60_000)).toBe("2026-01-01T00:00:00Z");
    expect(toIsoHour(Y0 + 31 * 60_000)).toBe("2026-01-01T01:00:00Z");
    expect(toIsoHour(Y0 + 5 * HOUR_MS + 1234)).toBe("2026-01-01T05:00:00Z");
    // 23:40 the day before rounds up across midnight.
    expect(toIsoHour(Y0 - 20 * 60_000)).toBe("2026-01-01T00:00:00Z");
    expect(toIsoHour(Y0 - 40 * 60_000)).toBe("2025-12-31T23:00:00Z");
    // A written instant parses back to the same window.
    const w = parseWindow(toIsoHour(Y0 + 3 * HOUR_MS), toIsoHour(Y0 + 200 * HOUR_MS));
    expect(w).toEqual({ fromMs: Y0 + 3 * HOUR_MS, toMs: Y0 + 200 * HOUR_MS });
  });
});

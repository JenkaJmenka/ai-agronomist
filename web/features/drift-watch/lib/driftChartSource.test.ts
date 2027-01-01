import { describe, expect, it } from "vitest";

import { type DriftSeries, seriesWindow } from "@/features/drift-watch/api/driftWatch";
import {
  chartSource,
  coversWindow,
  requestHours,
  speedSeries,
  yearBounds,
} from "@/features/drift-watch/lib/driftChartSource";

const DAY = 86_400_000;
const WEEK = 7 * DAY;
const ANCHOR = Date.parse("2026-12-27T23:00:00Z");
const iso = (ms: number) => new Date(ms).toISOString();

function series(fromMs: number, toMs: number, over: Partial<DriftSeries> = {}): DriftSeries {
  return {
    input_id: "in_1",
    kind: "paired_probes",
    target_channel: "chan_x",
    unit: "u",
    status: "armed",
    alert_state: "enabled",
    min_shift: 0.3,
    alert_floor: 0.5,
    window_start: iso(fromMs),
    window_end: iso(toMs),
    points: [],
    episodes: [],
    replay_mismatch: 0,
    reason: null,
    ...over,
  };
}

const TAIL = series(ANCHOR - 13 * WEEK, ANCHOR);
const YEAR = series(ANCHOR - 52 * WEEK, ANCHOR);
const INSIDE_TAIL = { fromMs: ANCHOR - 5 * WEEK, toMs: ANCHOR - 2 * WEEK };
const OLDER = { fromMs: ANCHOR - 30 * WEEK, toMs: ANCHOR - 27 * WEEK };
const WINDOWED = series(OLDER.fromMs, OLDER.toMs);

describe("drift chart source (ADR-117 L1-L3)", () => {
  it("takes the last 13 weeks when they cover the window, else the year, else the window series", () => {
    // The tail wins over a loaded year and a loaded window series.
    expect(chartSource(INSIDE_TAIL, { tail: TAIL, windowed: null, year: YEAR })).toEqual({
      name: "tail",
      series: TAIL,
    });
    expect(chartSource(INSIDE_TAIL, { tail: TAIL, windowed: null, year: null })?.name).toBe("tail");
    // An older window: the year when it is loaded, even with a window series at hand.
    expect(chartSource(OLDER, { tail: TAIL, windowed: WINDOWED, year: YEAR })).toEqual({
      name: "year",
      series: YEAR,
    });
    // Before the year: the window's own series.
    expect(chartSource(OLDER, { tail: TAIL, windowed: WINDOWED, year: null })).toEqual({
      name: "window",
      series: WINDOWED,
    });
    // Nothing covers the window yet: null, never a mix.
    expect(chartSource(OLDER, { tail: TAIL, windowed: null, year: undefined })).toBeNull();
    expect(chartSource(OLDER, { tail: TAIL, windowed: series(0, DAY), year: null })).toBeNull();
    expect(chartSource(INSIDE_TAIL, { tail: null, windowed: null, year: null })).toBeNull();
  });

  it("treats a series as covering only a window inside its own start and end and never one with a reason", () => {
    expect(coversWindow(TAIL, INSIDE_TAIL)).toBe(true);
    // Exactly the series' own span is covered.
    expect(coversWindow(TAIL, { fromMs: ANCHOR - 13 * WEEK, toMs: ANCHOR })).toBe(true);
    // One hour beyond either edge is not.
    expect(coversWindow(TAIL, { fromMs: ANCHOR - 13 * WEEK - 3_600_000, toMs: ANCHOR })).toBe(
      false,
    );
    expect(coversWindow(TAIL, { fromMs: ANCHOR - WEEK, toMs: ANCHOR + 3_600_000 })).toBe(false);
    expect(coversWindow(TAIL, OLDER)).toBe(false);
    // A series with a reason covers nothing, and neither does a missing one.
    expect(coversWindow({ ...TAIL, reason: "Not calibrated yet." }, INSIDE_TAIL)).toBe(false);
    expect(coversWindow(null, INSIDE_TAIL)).toBe(false);
    expect(coversWindow(undefined, INSIDE_TAIL)).toBe(false);
  });

  it("asks for whole hours that hold a window that is not hour-aligned", () => {
    const HOUR = 3_600_000;
    // From HH:40 to HH:20 of a later hour.
    const win = { fromMs: OLDER.fromMs + 40 * 60_000, toMs: OLDER.toMs + 20 * 60_000 };
    const asked = requestHours(win);
    expect(asked.fromMs).toBe(OLDER.fromMs);
    expect(asked.toMs).toBe(OLDER.toMs + HOUR);
    // The server echoes start and end: that series holds the window it was asked for.
    expect(coversWindow(series(asked.fromMs, asked.toMs), win)).toBe(true);
    // An hour-aligned window is asked for as it is.
    const aligned = requestHours(OLDER);
    expect(aligned.fromMs).toBe(OLDER.fromMs);
    expect(aligned.toMs).toBe(OLDER.toMs);
  });

  it("puts the year at the 52 weeks ending at the anchor and shifts it to hold an older episode", () => {
    const plain = yearBounds(ANCHOR, null);
    expect(plain).toEqual({ fromMs: ANCHOR - 52 * WEEK, toMs: ANCHOR });
    const same = seriesWindow(ANCHOR, 52, null);
    expect(plain).toEqual({ fromMs: same?.startMs, toMs: same?.endMs });
    // An episode inside the year keeps it.
    expect(yearBounds(ANCHOR, ANCHOR - 10 * WEEK)).toEqual(plain);
    // An episode 70 weeks back: the year is centred on it, as seriesWindow does.
    const focus = ANCHOR - 70 * WEEK;
    const shifted = yearBounds(ANCHOR, focus);
    const expected = seriesWindow(ANCHOR, 52, focus);
    expect(shifted).toEqual({ fromMs: expected?.startMs, toMs: expected?.endMs });
    expect(shifted.toMs).toBe(focus + 26 * WEEK);
    expect(shifted.fromMs).toBeLessThan(focus);
  });

  it("fits the speed on the last 13 weeks when the episode starts inside them and waits for the year otherwise", () => {
    const recent = { startMs: ANCHOR - 4 * WEEK, endMs: ANCHOR, ongoing: true };
    const old = { startMs: ANCHOR - 20 * WEEK, endMs: ANCHOR, ongoing: true };
    expect(speedSeries(recent, TAIL, null)).toBe(TAIL);
    expect(speedSeries(recent, TAIL, YEAR)).toBe(TAIL);
    // Starting exactly at the tail's start still fits on the tail.
    expect(speedSeries({ ...recent, startMs: ANCHOR - 13 * WEEK }, TAIL, null)).toBe(TAIL);
    // An episode older than the tail waits for the year.
    expect(speedSeries(old, TAIL, null)).toBeNull();
    expect(speedSeries(old, TAIL, YEAR)).toBe(YEAR);
    // No span: the year when loaded, else nothing.
    expect(speedSeries(null, TAIL, null)).toBeNull();
    expect(speedSeries(null, TAIL, YEAR)).toBe(YEAR);
  });
});

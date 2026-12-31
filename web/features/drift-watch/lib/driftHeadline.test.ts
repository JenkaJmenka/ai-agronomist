import { describe, expect, it } from "vitest";

import type { DriftSeriesPoint, DriftWatchEpisode } from "@/features/drift-watch/api/driftWatch";
import { DAY_MS, HOUR_MS } from "@/features/drift-watch/lib/driftChartWindow";
import { DASH } from "@/features/drift-watch/lib/driftFormat";
import {
  dataEndMs,
  driftDays,
  driftSpan,
  driftSpeedPerDay,
  formatDayCount,
  formatSignedAdaptive,
  formatSignedValue,
  gapAfterWindow,
  gapNow,
  gapOpposesEpisode,
} from "@/features/drift-watch/lib/driftHeadline";

const T0 = Date.parse("2026-10-01T00:00:00Z");
const at = (hours: number) => new Date(T0 + hours * HOUR_MS).toISOString();
const pt = (hours: number, fields: Partial<DriftSeriesPoint> = {}): DriftSeriesPoint => ({
  ts: at(hours),
  ...fields,
});
const hours = (n: number) => Array.from({ length: n }, (_, h) => h);

const episode = (fields: Partial<DriftWatchEpisode>): DriftWatchEpisode => ({
  input_id: "in-a",
  episode_id: "ep-1",
  target_channel: "chan_x",
  direction: "+",
  first_detected_ts: at(48),
  last_confirmed_ts: at(5 * 24 + 3),
  onset_estimate_ts: at(0),
  input_status_at_detection: "active",
  ongoing: false,
  armed: true,
  ...fields,
});

describe("drift headline numbers", () => {
  it("gap now is the 24 h mean of target minus reference for paired and of dev otherwise", () => {
    // 48 hourly points; the last 24 h (hours 24..47) read 0.5 high, the earlier ones 3 high.
    const points = hours(48).map((h) =>
      pt(h, { target: h >= 24 ? 10.5 : 13, reference: 10, dev: h >= 24 ? 0.25 : 1 }),
    );
    points.push({ ts: "not-a-date", target: 100, reference: 0, dev: 100 });
    expect(dataEndMs(points)).toBe(T0 + 47 * HOUR_MS);
    const series = { points, alert_floor: 10 };
    expect(gapNow(series, "paired").value).toBeCloseTo(0.5, 10);
    expect(gapNow(series, "deviation").value).toBeCloseTo(0.25, 10);

    // Reading low gives a negative gap.
    const low = hours(30).map((h) => pt(h, { target: 9, reference: 10, dev: -1 }));
    expect(gapNow({ points: low, alert_floor: 10 }, "paired").value).toBeCloseTo(-1, 10);
    expect(formatSignedValue(0.5, "u")).toBe("+0.5 u");
    expect(formatSignedValue(-1.26, "u")).toBe("-1.3 u");
    expect(formatSignedValue(-0.04, "")).toBe("+0.0");
  });

  it("gap is critical only when the 24 h mean absolute deviation reaches the alert floor", () => {
    // Last 24 h alternate ±0.5 (mean 0, mean |dev| 0.5); earlier hours are 0.
    const points = hours(48).map((h) => pt(h, { dev: h >= 24 ? (h % 2 === 0 ? 0.5 : -0.5) : 0 }));
    expect(gapNow({ points, alert_floor: 0.5 }, "deviation")).toEqual({
      value: 0,
      critical: true,
      endMs: T0 + 47 * HOUR_MS,
    });
    expect(gapNow({ points, alert_floor: 0.4 }, "deviation").critical).toBe(true);
    expect(gapNow({ points, alert_floor: 0.51 }, "deviation").critical).toBe(false);

    // A large deviation older than 24 h does not count.
    const old = hours(48).map((h) => pt(h, { dev: h >= 24 ? 0.1 : 5 }));
    expect(gapNow({ points: old, alert_floor: 0.5 }, "deviation").critical).toBe(false);
    // Paired mode uses |dev| too, not the target-reference gap.
    const paired = hours(30).map((h) => pt(h, { target: 12, reference: 10, dev: 0.1 }));
    expect(gapNow({ points: paired, alert_floor: 0.5 }, "paired")).toEqual({
      value: 2,
      critical: false,
      endMs: T0 + 29 * HOUR_MS,
    });
  });

  it("counts days to the end of the data for an ongoing episode and to last_confirmed_ts for an ended one", () => {
    const endOfData = T0 + 10 * DAY_MS + 5 * HOUR_MS;
    const ongoing = driftSpan(episode({ ongoing: true }), endOfData);
    expect(ongoing).toEqual({ startMs: T0, endMs: endOfData, ongoing: true });
    expect(driftDays(ongoing)).toBe(10);

    const ended = driftSpan(episode({ ongoing: false }), endOfData);
    expect(ended).toEqual({ startMs: T0, endMs: T0 + 5 * DAY_MS + 3 * HOUR_MS, ongoing: false });
    expect(driftDays(ended)).toBe(5);

    // Without an onset estimate the span starts at the first detection.
    const noOnset = driftSpan(episode({ ongoing: true, onset_estimate_ts: null }), endOfData);
    expect(noOnset?.startMs).toBe(T0 + 2 * DAY_MS);
    expect(driftDays(noOnset)).toBe(8);

    // Never below zero.
    expect(driftDays({ startMs: T0, endMs: T0 - DAY_MS, ongoing: false })).toBe(0);
    expect(formatDayCount(1)).toBe("1 day");
    expect(formatDayCount(5)).toBe("5 days");
    expect(formatDayCount(0)).toBe("0 days");
  });

  it("fits the drift speed per day and returns null under 48 h or 24 points", () => {
    const span = { startMs: T0, endMs: T0 + 72 * HOUR_MS, ongoing: true };
    // dev = 0.3 per day + 1; wild points outside the span are ignored.
    const points = [
      pt(-10, { dev: 50 }),
      ...hours(73).map((h) => pt(h, { dev: 1 + (0.3 * h) / 24 })),
      pt(80, { dev: -50 }),
      pt(30, { dev: null }),
    ];
    expect(driftSpeedPerDay(points, span)).toBeCloseTo(0.3, 10);

    // A downward drift gives a negative speed.
    const down = hours(73).map((h) => pt(h, { dev: (-0.6 * h) / 24 }));
    expect(driftSpeedPerDay(down, span)).toBeCloseTo(-0.6, 10);

    // 47 hourly points span 46 h: enough points, too short.
    const short = hours(47).map((h) => pt(h, { dev: (0.3 * h) / 24 }));
    expect(driftSpeedPerDay(short, span)).toBeNull();
    // Exactly 48 h and 49 points is enough.
    const just = hours(49).map((h) => pt(h, { dev: (0.3 * h) / 24 }));
    expect(driftSpeedPerDay(just, span)).toBeCloseTo(0.3, 10);
    // 12 points every 6 h span 66 h: long enough, too few.
    const sparse = hours(12).map((i) => pt(i * 6, { dev: (0.3 * i * 6) / 24 }));
    expect(driftSpeedPerDay(sparse, span)).toBeNull();
  });

  it("returns nulls for an input without an episode or without points", () => {
    expect(dataEndMs([])).toBeNull();
    expect(dataEndMs([{ ts: "bad" }])).toBeNull();
    expect(gapNow({ points: [], alert_floor: 0.5 }, "paired")).toEqual({
      value: null,
      critical: false,
      endMs: null,
    });
    // Points without any finite value.
    const blank = hours(5).map((h) => pt(h, { target: null, reference: null, dev: null }));
    expect(gapNow({ points: blank, alert_floor: 0.5 }, "deviation")).toEqual({
      value: null,
      critical: false,
      endMs: T0 + 4 * HOUR_MS,
    });

    expect(driftSpan(null, T0)).toBeNull();
    expect(driftSpan(undefined, T0)).toBeNull();
    // An ongoing episode with no data has no end.
    expect(driftSpan(episode({ ongoing: true }), dataEndMs([]))).toBeNull();
    expect(driftDays(null)).toBeNull();
    const points = hours(73).map((h) => pt(h, { dev: h }));
    expect(driftSpeedPerDay(points, null)).toBeNull();
    const ended = driftSpan(episode({ ongoing: false }), null);
    expect(driftSpeedPerDay([], ended)).toBeNull();

    expect(formatSignedValue(null, "u")).toBe(DASH);
    expect(formatDayCount(null)).toBe(DASH);
  });

  it("formats the drift speed with 2 to 3 significant digits", () => {
    const unit = "u/day";
    expect(formatSignedAdaptive(0.05, unit)).toBe("+0.05 u/day");
    expect(formatSignedAdaptive(0.0512, unit)).toBe("+0.051 u/day");
    expect(formatSignedAdaptive(0.00421, unit)).toBe("+0.0042 u/day");
    expect(formatSignedAdaptive(0.26, unit)).toBe("+0.26 u/day");
    expect(formatSignedAdaptive(-0.3, unit)).toBe("-0.3 u/day");
    expect(formatSignedAdaptive(1.234, unit)).toBe("+1.23 u/day");
    expect(formatSignedAdaptive(12.34, unit)).toBe("+12.3 u/day");
    expect(formatSignedAdaptive(123.4, unit)).toBe("+123 u/day");
    expect(formatSignedAdaptive(0.0004, unit)).toBe("0 u/day");
    expect(formatSignedAdaptive(-0.0004, unit)).toBe("0 u/day");
    expect(formatSignedAdaptive(0, unit)).toBe("0 u/day");
    expect(formatSignedAdaptive(null, unit)).toBe(DASH);
    expect(formatSignedAdaptive(Number.NaN, unit)).toBe(DASH);
    // Rounding into the next size class prints by the rounded value's class.
    expect(formatSignedAdaptive(9.996, unit)).toBe("+10 u/day");
    expect(formatSignedAdaptive(99.96, unit)).toBe("+100 u/day");
    // No unit, no trailing space; never an exponent.
    expect(formatSignedAdaptive(0.0012, "")).toBe("+0.0012");
    expect(formatSignedAdaptive(-1234567, " ")).toBe("-1234567");
  });

  it("calls the gap later than the chart only when the data end after the window", () => {
    const windowTo = T0 + 18 * DAY_MS;
    expect(gapAfterWindow(windowTo + 1, windowTo)).toBe(true);
    expect(gapAfterWindow(windowTo, windowTo)).toBe(false);
    expect(gapAfterWindow(windowTo - 1, windowTo)).toBe(false);
    expect(gapAfterWindow(null, windowTo)).toBe(false);
    expect(gapAfterWindow(windowTo + 1, null)).toBe(false);
    expect(gapAfterWindow(windowTo + 1, undefined)).toBe(false);
  });

  it("returns the end of the data with the gap", () => {
    // The last parseable point is at hour 35; a bad timestamp after it is skipped.
    const points = [...hours(36).map((h) => pt(h, { dev: 1 })), { ts: "bad", dev: 9 }];
    expect(gapNow({ points, alert_floor: 0.5 }, "deviation").endMs).toBe(T0 + 35 * HOUR_MS);
    expect(gapNow({ points: [], alert_floor: 0.5 }, "deviation").endMs).toBeNull();
  });

  it("calls a gap opposite only when its printed sign is against the episode direction", () => {
    // A downward episode with a positive gap, an upward one with a negative gap.
    expect(gapOpposesEpisode(3.8, "-")).toBe(true);
    expect(gapOpposesEpisode(-1, "+")).toBe(true);
    // The gap follows the episode.
    expect(gapOpposesEpisode(-2.1, "-")).toBe(false);
    expect(gapOpposesEpisode(0.7, "+")).toBe(false);
    // Values that print as 0.0 (or -0.0 before the sign rule) are never opposite.
    expect(gapOpposesEpisode(0.04, "-")).toBe(false);
    expect(gapOpposesEpisode(-0.04, "+")).toBe(false);
    // The smallest value that prints as +0.1 is opposite.
    expect(gapOpposesEpisode(0.05, "-")).toBe(true);
    // No value or no direction.
    expect(gapOpposesEpisode(null, "-")).toBe(false);
    expect(gapOpposesEpisode(3.8, null)).toBe(false);
  });
});

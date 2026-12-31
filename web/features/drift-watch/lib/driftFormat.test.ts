import { afterEach, describe, expect, it, vi } from "vitest";

import type { DriftWatchEpisode, DriftWatchInput } from "@/features/drift-watch/api/driftWatch";
import {
  axisTickValues,
  DASH,
  detectionText,
  directionArrow,
  falseAlarmText,
  formatDate,
  formatDecimal,
  formatTs,
  offsetText,
  outOfSampleText,
} from "@/features/drift-watch/lib/driftFormat";

const episode = (extra: Partial<DriftWatchEpisode>): DriftWatchEpisode => ({
  input_id: "in1",
  episode_id: "ep1",
  target_channel: "chan_a",
  direction: "+",
  first_detected_ts: "2026-10-01T04:00:00Z",
  last_confirmed_ts: "2026-10-01T08:00:00Z",
  input_status_at_detection: "armed",
  ongoing: false,
  armed: true,
  ...extra,
});

describe("offsetText", () => {
  it("prefers the signed robust offset", () => {
    // The robust value wins over the legacy magnitude and keeps its own sign,
    // even against the episode's direction.
    expect(
      offsetText(episode({ direction: "+", offset_robust: -0.4567, offset_estimate: 0.9 })),
    ).toBe("-0.457");
    expect(offsetText(episode({ direction: "-", offset_robust: 0.25 }))).toBe("+0.250");
  });

  it("signs the legacy magnitude by direction", () => {
    expect(offsetText(episode({ direction: "-", offset_estimate: 0.5 }))).toBe("-0.500");
    expect(offsetText(episode({ direction: "+", offset_estimate: -0.5 }))).toBe("+0.500");
  });

  it("returns null without an offset", () => {
    expect(offsetText(episode({ offset_robust: null, offset_estimate: null }))).toBeNull();
    expect(offsetText(episode({}))).toBeNull();
  });
});

const input = (extra: Partial<DriftWatchInput>): DriftWatchInput => ({
  input_id: "in1",
  kind: "paired_probes",
  target_channel: "chan_a",
  status: "armed",
  status_reason: "",
  updated_at: "2026-10-01T00:00:00Z",
  ...extra,
});

describe("input calibration texts", () => {
  it("formats the false-alarm, detection and out-of-sample texts with a dash for missing values", () => {
    expect(DASH).toBe("—");
    const full = input({ false_alarm_rate: 0.55, detection_rate: 0.91, oos_count: 2, budget: 3 });
    expect(falseAlarmText(full)).toBe("0.55/mo");
    expect(detectionText(full)).toBe("91%");
    expect(outOfSampleText(full)).toBe("2 of 3 in 13 weeks");

    const bare = input({
      false_alarm_rate: null,
      detection_rate: null,
      oos_count: null,
      budget: 3,
    });
    expect(falseAlarmText(bare)).toBe("—");
    expect(detectionText(bare)).toBe("—");
    expect(outOfSampleText(bare)).toBe("—");
    // A count without a budget has nothing to be measured against.
    expect(outOfSampleText(input({ oos_count: 2 }))).toBe("—");
  });
});

describe("directionArrow", () => {
  it("maps a direction to an arrow", () => {
    expect(directionArrow("+")).toBe("↑");
    expect(directionArrow("-")).toBe("↓");
  });
});

describe("number and date formatting (ADR-117 H1, H4)", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("prints decimals with a dot and no grouping", () => {
    vi.stubGlobal("navigator", { ...navigator, language: "de-DE" });
    expect(formatDecimal(22.5, 1)).toBe("22.5");
    expect(formatDecimal(1234.5, 1)).toBe("1234.5");
    expect(formatDecimal(-1.25, 2)).toBe("-1.25");
    expect(formatDecimal(3, 0)).toBe("3");
  });

  it("prints axis ticks with a dot and only the decimals the step needs", () => {
    vi.stubGlobal("navigator", { ...navigator, language: "de-DE" });
    expect(navigator.language).toBe("de-DE");
    expect(axisTickValues(null, [20, 22.5, 25], 1, 50, 2.5)).toEqual(["20", "22.5", "25"]);
    expect(axisTickValues(null, [1000, 1500], 1, 50, 500)).toEqual(["1000", "1500"]);
    expect(axisTickValues(null, [0, 0.05, 0.1], 1, 50, 0.05)).toEqual(["0", "0.05", "0.1"]);
    // Never more than 4 decimals.
    expect(axisTickValues(null, [0.123456], 1, 50, 0.000001)).toEqual(["0.1235"]);
  });

  it("prints the date of a timestamp as formatTs does", () => {
    const x = "2026-12-10T08:30:00Z";
    // Noon UTC is the same calendar day from UTC-12 to UTC+11: day, month and two-digit year in
    // whatever order the locale prints them, and no time part.
    const noon = formatDate("2026-12-10T12:00:00Z");
    expect((noon.match(/\d+/g) ?? []).sort()).toEqual(["10", "12", "26"]);
    expect(noon).not.toContain(":");
    expect(formatTs(x).startsWith(formatDate(x))).toBe(true);
    expect(formatTs(x)).not.toBe(formatDate(x));
    // Epoch milliseconds print the same day as the ISO string.
    expect(formatDate(Date.parse(x))).toBe(formatDate(x));
    expect(formatDate("not-a-date")).toBe("not-a-date");
  });

  it("prints a timestamp given as milliseconds as it prints its ISO string", () => {
    const x = "2026-12-27T18:45:00Z";
    expect(formatTs(Date.parse(x))).toBe(formatTs(x));
    expect(formatTs(Date.parse(x))).toContain(formatDate(x));
    expect(formatTs(Date.parse(x))).not.toBe(String(Date.parse(x)));
  });
});

import { describe, expect, it } from "vitest";

import type { DriftWatchEpisode, DriftWatchInput } from "@/features/drift-watch/api/driftWatch";
import {
  DASH,
  detectionText,
  directionArrow,
  falseAlarmText,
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

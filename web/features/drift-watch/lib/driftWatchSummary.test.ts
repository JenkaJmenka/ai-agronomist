import { describe, expect, it } from "vitest";

import type { DriftWatchEpisode, DriftWatchInput } from "@/features/drift-watch/api/driftWatch";
import { summarizeDriftWatch } from "@/features/drift-watch/lib/driftWatchSummary";

const input = (id: string, status: string, alertState?: string): DriftWatchInput => ({
  input_id: id,
  kind: "paired_probes",
  target_channel: `chan_${id}`,
  status,
  status_reason: "",
  updated_at: "2026-12-01T00:00:00+00:00",
  alert_state: alertState,
});

const episode = (id: string, ongoing: boolean, label?: string | null): DriftWatchEpisode => ({
  input_id: "in1",
  episode_id: id,
  target_channel: "chan_in1",
  direction: "+",
  first_detected_ts: "2026-11-01T00:00:00+00:00",
  last_confirmed_ts: "2026-11-02T00:00:00+00:00",
  input_status_at_detection: "armed",
  ongoing,
  armed: true,
  label,
});

describe("summarizeDriftWatch", () => {
  it("counts ongoing and unlabelled episodes", () => {
    const episodes = [
      episode("e1", true, null),
      episode("e2", true, "confirmed_drift"),
      episode("e3", false, undefined),
      episode("e4", false, ""),
      episode("e5", false, "false_alarm"),
    ];
    const summary = summarizeDriftWatch([], episodes, 50);
    expect(summary.ongoing).toBe(2);
    expect(summary.needReview).toBe(3);
  });

  it("orders statuses armed, shadow, uncalibrated and sums the rest as other", () => {
    const inputs = [
      input("a", "uncalibrated"),
      input("b", "derived"),
      input("c", "shadow"),
      input("d", "armed"),
      input("e", "armed"),
      input("f", "made_up_status"),
    ];
    const summary = summarizeDriftWatch(inputs, [], 50);
    expect(summary.inputsTotal).toBe(6);
    expect(summary.inputsByStatus).toEqual([
      { status: "armed", count: 2 },
      { status: "shadow", count: 1 },
      { status: "uncalibrated", count: 1 },
      { status: "other", count: 2 },
    ]);
  });

  it("omits a status with no input", () => {
    const summary = summarizeDriftWatch([input("a", "uncalibrated"), input("b", "armed")], [], 50);
    expect(summary.inputsByStatus).toEqual([
      { status: "armed", count: 1 },
      { status: "uncalibrated", count: 1 },
    ]);
    expect(summarizeDriftWatch([], [], 50).inputsByStatus).toEqual([]);
  });

  it("counts only enabled alert states", () => {
    const inputs = [
      input("a", "armed", "enabled"),
      input("b", "armed", "eligible"),
      input("c", "armed", "suspended"),
      input("d", "shadow", "off"),
      input("e", "shadow"),
      input("f", "armed", "enabled"),
    ];
    expect(summarizeDriftWatch(inputs, [], 50).alertsEnabled).toBe(2);
  });

  it("flags a list at the limit as capped", () => {
    const three = [episode("e1", false), episode("e2", false), episode("e3", false)];
    expect(summarizeDriftWatch([], three, 3).episodesCapped).toBe(true);
    expect(summarizeDriftWatch([], three, 4).episodesCapped).toBe(false);
    expect(summarizeDriftWatch([], three.slice(0, 2), 3).episodesCapped).toBe(false);
  });
});

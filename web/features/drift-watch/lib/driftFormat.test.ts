import { describe, expect, it } from "vitest";

import type { DriftWatchEpisode } from "@/features/drift-watch/api/driftWatch";
import { offsetText } from "@/features/drift-watch/lib/driftFormat";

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

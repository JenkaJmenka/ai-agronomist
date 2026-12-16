import { describe, expect, it } from "vitest";

import type { DriftWatchEpisode, DriftWatchInput } from "@/features/drift-watch/api/driftWatch";
import {
  filterAndSortEpisodes,
  inputFilterOptions,
} from "@/features/drift-watch/lib/driftEpisodeFilter";
import { episodeKey } from "@/features/drift-watch/lib/driftSeries";

const ep = (
  id: string,
  inputId: string,
  firstDetected: string,
  ongoing: boolean,
  channel = `chan_${inputId}`,
): DriftWatchEpisode => ({
  input_id: inputId,
  episode_id: id,
  target_channel: channel,
  direction: "+",
  first_detected_ts: firstDetected,
  last_confirmed_ts: firstDetected,
  input_status_at_detection: "armed",
  ongoing,
  armed: true,
});

const input = (id: string, channel: string, kind: string): DriftWatchInput => ({
  input_id: id,
  kind,
  target_channel: channel,
  status: "armed",
  status_reason: "",
  updated_at: "2026-12-01T00:00:00Z",
});

const EPISODES = [
  ep("old-ended", "in1", "2026-10-01T00:00:00Z", false),
  ep("new-ended", "in2", "2026-11-20T00:00:00Z", false),
  ep("old-ongoing", "in2", "2026-09-01T00:00:00Z", true),
  ep("new-ongoing", "in1", "2026-11-01T00:00:00Z", true),
  ep("tie-a", "in1", "2026-10-15T00:00:00Z", false),
  ep("tie-b", "in2", "2026-10-15T00:00:00Z", false),
];

const ids = (list: readonly DriftWatchEpisode[]) => list.map((e) => e.episode_id);

describe("filterAndSortEpisodes", () => {
  it("puts ongoing episodes first, then newest first", () => {
    const sorted = filterAndSortEpisodes(EPISODES, { show: "all", inputId: null });
    expect(ids(sorted)).toEqual([
      "new-ongoing",
      "old-ongoing",
      "new-ended",
      "tie-a",
      "tie-b",
      "old-ended",
    ]);
    // Stable for ties and does not reorder the caller's array.
    expect(ids(EPISODES)[0]).toBe("old-ended");
  });

  it("keeps only ongoing episodes for show ongoing", () => {
    const kept = filterAndSortEpisodes(EPISODES, { show: "ongoing", inputId: null });
    expect(ids(kept)).toEqual(["new-ongoing", "old-ongoing"]);
  });

  it("keeps only the chosen input", () => {
    const kept = filterAndSortEpisodes(EPISODES, { show: "all", inputId: "in2" });
    expect(ids(kept)).toEqual(["old-ongoing", "new-ended", "tie-b"]);
    const both = filterAndSortEpisodes(EPISODES, { show: "ongoing", inputId: "in2" });
    expect(ids(both)).toEqual(["old-ongoing"]);
  });

  it("keeps the linked episode under show ongoing but not under another input", () => {
    const linked = EPISODES[0]; // old-ended, in1
    const linkedKey = episodeKey(linked.input_id, linked.direction, linked.first_detected_ts);
    const kept = filterAndSortEpisodes(EPISODES, { show: "ongoing", inputId: null, linkedKey });
    expect(ids(kept)).toEqual(["new-ongoing", "old-ongoing", "old-ended"]);
    const otherInput = filterAndSortEpisodes(EPISODES, {
      show: "ongoing",
      inputId: "in2",
      linkedKey,
    });
    expect(ids(otherInput)).toEqual(["old-ongoing"]);
    const unlinked = filterAndSortEpisodes(EPISODES, {
      show: "ongoing",
      inputId: null,
      linkedKey: null,
    });
    expect(ids(unlinked)).toEqual(["new-ongoing", "old-ongoing"]);
  });

  it("lists inputs then episode-only inputs and names a shared channel by kind", () => {
    const inputs = [
      input("in_b", "chan_shared", "virtual_sensor"),
      input("in_a", "chan_solo", "paired_probes"),
      input("in_c", "chan_shared", "paired_probes"),
    ];
    const episodes = [
      ep("e1", "in_a", "2026-10-01T00:00:00Z", false, "chan_solo"),
      ep("e2", "in_gone", "2026-10-01T00:00:00Z", false, "chan_shared"),
      ep("e3", "in_gone", "2026-10-02T00:00:00Z", false, "chan_shared"),
    ];
    expect(inputFilterOptions(inputs, episodes)).toEqual([
      { value: "in_b", label: "chan_shared (Predicted from other sensors)" },
      { value: "in_a", label: "chan_solo" },
      { value: "in_c", label: "chan_shared (Paired probes)" },
      { value: "in_gone", label: "chan_shared" },
    ]);
  });
});

import { describe, expect, it } from "vitest";

import { EPISODE_JUMP_KEYS, episodeBandFromParams } from "@/features/monitoring/lib/episodeJump";

const START = "2026-06-01T00:00:00.000Z";
const END = "2026-06-01T06:00:00.000Z";
const START_SEC = Date.parse(START) / 1000;
const END_SEC = Date.parse(END) / 1000;

describe("episodeBandFromParams", () => {
  it("builds a band from the two URL values", () => {
    expect(EPISODE_JUMP_KEYS).toEqual(["episodeId", "episodeFrom", "episodeTo"]);
    expect(episodeBandFromParams(START, END)).toEqual([START_SEC, END_SEC]);
    // A non-UTC offset names the same instant.
    expect(episodeBandFromParams("2026-06-01T02:00:00+02:00", END)).toEqual([START_SEC, END_SEC]);
  });

  it("returns null when a value is missing, unparseable or the end is before the start", () => {
    expect(episodeBandFromParams(null, END)).toBeNull();
    expect(episodeBandFromParams(START, null)).toBeNull();
    expect(episodeBandFromParams("", END)).toBeNull();
    expect(episodeBandFromParams("not-a-date", END)).toBeNull();
    expect(episodeBandFromParams(START, "2026-13-45T99:00")).toBeNull();
    expect(episodeBandFromParams(END, START)).toBeNull();
  });

  it("widens a very short span to a visible band", () => {
    // Zero-length span (a single instant): 60 s on each side.
    expect(episodeBandFromParams(START, START)).toEqual([START_SEC - 60, START_SEC + 60]);
    // 30 s span: still under 120 s, widened.
    const thirty = new Date(Date.parse(START) + 30_000).toISOString();
    expect(episodeBandFromParams(START, thirty)).toEqual([START_SEC - 60, START_SEC + 90]);
    // Exactly 120 s is visible as is.
    const twoMin = new Date(Date.parse(START) + 120_000).toISOString();
    expect(episodeBandFromParams(START, twoMin)).toEqual([START_SEC, START_SEC + 120]);
  });
});

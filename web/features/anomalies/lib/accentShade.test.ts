import { describe, expect, it } from "vitest";
import { accentShade, LEVEL_PERCENT } from "./accentShade";

describe("accentShade", () => {
  it("keeps the shade shares per level", () => {
    expect(LEVEL_PERCENT).toEqual([0, 25, 45, 70, 95]);
  });

  it.each([
    [1, "color-mix(in srgb, var(--accent) 25%, transparent)"],
    [2, "color-mix(in srgb, var(--accent) 45%, transparent)"],
    [3, "color-mix(in srgb, var(--accent) 70%, transparent)"],
    [4, "color-mix(in srgb, var(--accent) 95%, transparent)"],
  ])("level %i gives %s", (level, expected) => {
    expect(accentShade(level)).toBe(expected);
  });

  it("caps levels above 4 at the level-4 share", () => {
    expect(accentShade(9)).toBe("color-mix(in srgb, var(--accent) 95%, transparent)");
    expect(accentShade(9)).toBe(accentShade(4));
  });
});

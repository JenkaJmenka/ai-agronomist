import { describe, expect, it } from "vitest";

import {
  alertLimits,
  factLabel,
  formatNumber,
  formatShare,
} from "@/features/anomalies/lib/formatEvidence";

describe("formatEvidence", () => {
  it("formats numbers and nulls", () => {
    expect(formatNumber(null)).toBe("—");
    expect(formatNumber(Number.NaN)).toBe("—");
    expect(formatNumber(2)).toBe("2");
    expect(formatNumber(2.5)).toBe("2.5");
    expect(formatNumber(2.45678)).toBe("2.457");
    expect(formatNumber(-0.1234)).toBe("-0.123");
    expect(formatNumber(1234.5)).toBe("1234.5");
    expect(formatNumber(0)).toBe("0");
  });

  it("formats a share as a percentage", () => {
    expect(formatShare(null)).toBe("—");
    expect(formatShare(0.834)).toBe("83%");
    expect(formatShare(0.836)).toBe("84%");
    expect(formatShare(1)).toBe("100%");
    expect(formatShare(0)).toBe("0%");
  });

  it("computes the alert limits from median, scale and k", () => {
    expect(alertLimits(0.5, 0.25, 4)).toEqual({ lower: -0.5, upper: 1.5 });
    expect(alertLimits(10, 2, 3)).toEqual({ lower: 4, upper: 16 });
    expect(alertLimits(null, 0.25, 4)).toBeNull();
    expect(alertLimits(0.5, null, 4)).toBeNull();
    expect(alertLimits(0.5, 0.25, null)).toBeNull();
  });

  it("labels a fact key without a lookup table", () => {
    expect(factLabel("min_hours")).toBe("Min hours");
    expect(factLabel("zz_never_seen_key")).toBe("Zz never seen key");
    expect(factLabel("spread")).toBe("Spread");
    expect(factLabel("")).toBe("");
  });
});

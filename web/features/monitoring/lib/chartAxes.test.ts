import { describe, expect, it } from "vitest";

import { computeAxisLayout, normalizeSeries } from "@/features/monitoring/lib/chartAxes";

const all = ["temperature", "humidity", "vpd", "co2"];

describe("computeAxisLayout", () => {
  it("uses one axis for one unit", () => {
    const l = computeAxisLayout(all, new Set(["temperature"]), true);
    expect(l.mode).toBe("single");
    expect(l.axes).toHaveLength(1);
    expect(l.axes[0].label).toBe("°C");
    expect(l.axes[0].soleChannelIndex).toBe(0);
  });

  it("puts °C left and % right by unit, not by value range", () => {
    const l = computeAxisLayout(all, new Set(["temperature", "humidity"]), true);
    expect(l.mode).toBe("dual");
    expect(l.axes.map((a) => [a.side, a.label])).toEqual([
      ["left", "°C"],
      ["right", "%"],
    ]);
    expect(l.scaleByChannel[0]).toBe("u0");
    expect(l.scaleByChannel[1]).toBe("u1");
  });

  it("ignores hidden channels when counting units", () => {
    const l = computeAxisLayout(all, new Set(["temperature", "humidity"]), true);
    expect(l.overflow).toBe(false);
  });

  it("normalizes on one axis when 3 units show and normalize is on", () => {
    const l = computeAxisLayout(all, new Set(["temperature", "humidity", "vpd"]), true);
    expect(l.overflow).toBe(true);
    expect(l.mode).toBe("normalized");
    expect(new Set(l.scaleByChannel).size).toBe(1);
  });

  it("keeps two axes and shares left for extra units when normalize is off", () => {
    const l = computeAxisLayout(all, new Set(["temperature", "humidity", "vpd"]), false);
    expect(l.mode).toBe("dual");
    expect(l.overflow).toBe(true);
    expect(l.scaleByChannel[2]).toBe("u0");
  });
});

describe("normalizeSeries", () => {
  it("maps to 0..100 and keeps gaps", () => {
    expect(normalizeSeries([10, null, 20, 15])).toEqual([0, null, 100, 50]);
  });
  it("puts a flat series at 50", () => {
    expect(normalizeSeries([5, 5])).toEqual([50, 50]);
  });
});

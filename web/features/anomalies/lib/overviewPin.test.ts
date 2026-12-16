import { describe, expect, it } from "vitest";

import {
  activeOverviewPin,
  type OverviewPin,
  type OverviewPinParams,
  showDayValues,
  showPeriodValues,
} from "@/features/anomalies/lib/overviewPin";

// Envelope strings as the readings return them: not ISO-normalised on purpose.
const PERIOD_START = "2026-12-01T00:00:00+00:00";
const PERIOD_END = "2026-12-05T23:00:00+00:00";

function params(over: Partial<OverviewPinParams> = {}): OverviewPinParams {
  return {
    from: new Date("2026-12-03T00:00:00.000Z"),
    to: new Date("2026-12-04T00:00:00.000Z"),
    overviewFrom: PERIOD_START,
    overviewTo: PERIOD_END,
    ...over,
  };
}

describe("activeOverviewPin", () => {
  it("is active for a UTC day inside the period", () => {
    expect(activeOverviewPin(params())).toEqual({
      windowStart: PERIOD_START,
      windowEnd: PERIOD_END,
      day: "2026-12-03",
    });
  });

  it("returns the window strings byte for byte", () => {
    const pin = activeOverviewPin(params());
    expect(pin?.windowStart).toBe("2026-12-01T00:00:00+00:00");
    expect(pin?.windowEnd).toBe("2026-12-05T23:00:00+00:00");
    expect(pin?.windowStart).not.toBe(new Date(PERIOD_START).toISOString());
  });

  it("is active on the first and the last day of the period", () => {
    expect(
      activeOverviewPin(
        params({
          from: new Date("2026-12-01T00:00:00.000Z"),
          to: new Date("2026-12-02T00:00:00.000Z"),
        }),
      )?.day,
    ).toBe("2026-12-01");
    expect(
      activeOverviewPin(
        params({
          from: new Date("2026-12-05T00:00:00.000Z"),
          to: new Date("2026-12-06T00:00:00.000Z"),
        }),
      )?.day,
    ).toBe("2026-12-05");
  });

  it("is null when from is not 00:00 UTC", () => {
    expect(
      activeOverviewPin(
        params({
          from: new Date("2026-12-03T01:00:00.000Z"),
          to: new Date("2026-12-04T01:00:00.000Z"),
        }),
      ),
    ).toBeNull();
  });

  it("is null when to - from is not one day", () => {
    expect(activeOverviewPin(params({ to: new Date("2026-12-05T00:00:00.000Z") }))).toBeNull();
    expect(activeOverviewPin(params({ to: new Date("2026-12-03T23:00:00.000Z") }))).toBeNull();
  });

  it("is null when the day is outside the period", () => {
    expect(
      activeOverviewPin(
        params({
          from: new Date("2026-12-07T00:00:00.000Z"),
          to: new Date("2026-12-08T00:00:00.000Z"),
        }),
      ),
    ).toBeNull();
    expect(
      activeOverviewPin(
        params({
          from: new Date("2026-11-30T00:00:00.000Z"),
          to: new Date("2026-12-01T00:00:00.000Z"),
        }),
      ),
    ).toBeNull();
  });

  it("is null when a param is missing", () => {
    expect(activeOverviewPin(params({ from: null }))).toBeNull();
    expect(activeOverviewPin(params({ to: null }))).toBeNull();
    expect(activeOverviewPin(params({ overviewFrom: null }))).toBeNull();
    expect(activeOverviewPin(params({ overviewTo: null }))).toBeNull();
  });

  it("is null when overviewFrom does not parse", () => {
    expect(activeOverviewPin(params({ overviewFrom: "not-a-date" }))).toBeNull();
    expect(activeOverviewPin(params({ overviewTo: "" }))).toBeNull();
  });

  it("is null when overviewFrom is not before overviewTo", () => {
    expect(
      activeOverviewPin(params({ overviewFrom: PERIOD_END, overviewTo: PERIOD_START })),
    ).toBeNull();
    expect(
      activeOverviewPin(params({ overviewFrom: PERIOD_END, overviewTo: PERIOD_END })),
    ).toBeNull();
  });
});

describe("showDayValues", () => {
  it("narrows the page to the UTC day and pins the current window", () => {
    const values = showDayValues("2026-12-03", PERIOD_START, PERIOD_END, null);
    expect(values.from.toISOString()).toBe("2026-12-03T00:00:00.000Z");
    expect(values.to.toISOString()).toBe("2026-12-04T00:00:00.000Z");
    expect(values.overviewFrom).toBe(PERIOD_START);
    expect(values.overviewTo).toBe(PERIOD_END);
  });

  it("keeps the pinned strings when a pin is active", () => {
    const pin: OverviewPin = {
      windowStart: PERIOD_START,
      windowEnd: PERIOD_END,
      day: "2026-12-03",
    };
    const values = showDayValues(
      "2026-12-04",
      "2026-12-03T00:00:00+00:00",
      "2026-12-03T23:00:00+00:00",
      pin,
    );
    expect(values.from.toISOString()).toBe("2026-12-04T00:00:00.000Z");
    expect(values.overviewFrom).toBe(PERIOD_START);
    expect(values.overviewTo).toBe(PERIOD_END);
  });
});

describe("showPeriodValues", () => {
  it("restores the period as dates and removes the pin params", () => {
    const values = showPeriodValues({
      windowStart: PERIOD_START,
      windowEnd: PERIOD_END,
      day: "2026-12-03",
    });
    expect(values.from.toISOString()).toBe("2026-12-01T00:00:00.000Z");
    expect(values.to.toISOString()).toBe("2026-12-05T23:00:00.000Z");
    expect(values.overviewFrom).toBeNull();
    expect(values.overviewTo).toBeNull();
  });
});

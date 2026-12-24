import { describe, expect, it } from "vitest";

import {
  formatPeriod,
  kindLabel,
  validatePeriodDraft,
} from "@/features/configuration/lib/regimePeriods";

describe("regime period helpers", () => {
  it("labels the two kinds", () => {
    expect(kindLabel("empty")).toBe("Empty greenhouse");
    expect(kindLabel("no_crop")).toBe("No crop");
  });

  it("formats an open period", () => {
    expect(formatPeriod("2025-02-01", null)).toBe("2025-02-01 – open");
    expect(formatPeriod("2025-02-01", "2025-02-10")).toBe("2025-02-01 – 2025-02-10");
  });

  it("refuses an end before the start", () => {
    expect(
      validatePeriodDraft({ start_date: "2025-02-10", end_date: "2025-02-09", noEnd: false }),
    ).toBe("The end date is before the start date.");
    expect(validatePeriodDraft({ start_date: "", end_date: "", noEnd: true })).toBe(
      "A start date is required.",
    );
    // One-day period: end equal to start is allowed.
    expect(
      validatePeriodDraft({ start_date: "2025-02-10", end_date: "2025-02-10", noEnd: false }),
    ).toBeNull();
  });

  it("accepts a period in the past", () => {
    expect(
      validatePeriodDraft({ start_date: "2019-03-01", end_date: "2019-04-15", noEnd: false }),
    ).toBeNull();
    expect(validatePeriodDraft({ start_date: "2019-03-01", end_date: "", noEnd: true })).toBeNull();
  });
});

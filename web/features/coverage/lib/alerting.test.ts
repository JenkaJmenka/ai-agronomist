import { describe, expect, it } from "vitest";

import { alertingState, muteResultText } from "@/features/coverage/lib/alerting";

const base = { detector_id: "range", muted_by: null, muted_at: null };

describe("alertingState", () => {
  it("server switch wins over everything", () => {
    expect(alertingState({ forced_off: true, alerting_enabled: true, muted: false })).toBe(
      "forced_off",
    );
    expect(alertingState({ forced_off: true, alerting_enabled: false, muted: true })).toBe(
      "forced_off",
    );
  });

  it("off in code when neither enabled nor muted", () => {
    expect(alertingState({ forced_off: false, alerting_enabled: false, muted: false })).toBe(
      "off_in_code",
    );
  });

  it("on when effectively enabled; muted when an operator muted it", () => {
    expect(alertingState({ forced_off: false, alerting_enabled: true, muted: false })).toBe("on");
    expect(alertingState({ forced_off: false, alerting_enabled: false, muted: true })).toBe(
      "muted",
    );
  });
});

describe("muteResultText", () => {
  it("says why alerting stays off after an unmute", () => {
    expect(
      muteResultText({ ...base, muted: false, forced_off: true, alerting_enabled: false }),
    ).toContain("switched off on the server");
    expect(
      muteResultText({ ...base, muted: false, forced_off: false, alerting_enabled: false }),
    ).toContain("not enabled for alerting");
    expect(
      muteResultText({ ...base, muted: false, forced_off: false, alerting_enabled: true }),
    ).toBe("Unmuted. Alerting is on again.");
  });
});

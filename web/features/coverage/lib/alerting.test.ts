import { describe, expect, it } from "vitest";

import {
  alertingLabel,
  alertingState,
  alertingTitle,
  muteResultText,
} from "@/features/coverage/lib/alerting";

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

  it("allowed when the switch allows it; muted when an operator muted it", () => {
    expect(alertingState({ forced_off: false, alerting_enabled: true, muted: false })).toBe(
      "allowed",
    );
    expect(alertingState({ forced_off: false, alerting_enabled: false, muted: true })).toBe(
      "muted",
    );
  });

  it("unknown (null) when the payload does not carry forced_off", () => {
    expect(alertingState({ forced_off: undefined, alerting_enabled: true, muted: false })).toBe(
      null,
    );
  });
});

describe("alertingLabel and alertingTitle", () => {
  it("says 'Alerting on' only when the row's state is alerting", () => {
    const row = { state: "alerting", state_reason: null };
    expect(alertingLabel(row, "allowed")).toBe("Alerting on");
    expect(alertingTitle(row, "allowed")).toContain("This detector sends alerts");
  });

  it.each([
    ["calibrating", null],
    ["shadow", "shadow: budget not yet met"],
    ["shadow", "shadow: over budget"],
  ])("does not claim alerts for a %s row (%s)", (state, reason) => {
    const row = { state, state_reason: reason };
    expect(alertingLabel(row, "allowed")).toBe("Alerting allowed");
    const title = alertingTitle(row, "allowed");
    expect(title).not.toContain("This detector sends alerts");
    expect(title).toContain(`sends no alerts right now: its state is ${state}`);
    if (reason) expect(title).toContain(reason);
  });

  it("muted title says unmuting takes effect at the next run and only within budget", () => {
    const title = alertingTitle({ state: "shadow", state_reason: null }, "muted");
    expect(title).toContain("next run");
    expect(title).toContain("within its alert budget");
  });

  it("labels the unknown state", () => {
    expect(alertingLabel({ state: "alerting" }, null)).toBe("Alerting unknown");
  });
});

describe("muteResultText", () => {
  it("says a mute applies from the next run", () => {
    expect(
      muteResultText({ ...base, muted: true, forced_off: false, alerting_enabled: false }),
    ).toBe("Muted. From the next run this detector sends no new alerts until it is unmuted.");
  });

  it("says why alerting stays off after an unmute", () => {
    expect(
      muteResultText({ ...base, muted: false, forced_off: true, alerting_enabled: false }),
    ).toContain("switched off on the server");
    expect(
      muteResultText({ ...base, muted: false, forced_off: false, alerting_enabled: false }),
    ).toContain("not enabled for alerting");
  });

  it("never claims alerting is on again after an unmute: next run, within budget", () => {
    const text = muteResultText({
      ...base,
      muted: false,
      forced_off: false,
      alerting_enabled: true,
    });
    expect(text).toBe(
      "Unmuted. Alerting can resume from the next run, and only if the site is within its alert budget.",
    );
    expect(text).not.toContain("on again");
  });
});

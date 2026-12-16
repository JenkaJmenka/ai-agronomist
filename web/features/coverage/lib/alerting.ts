import type { DetectorMuteResult, SiteDetector } from "@/features/coverage/api/coverage";

/**
 * What the Alerting cell shows for one detector row. The server switch wins,
 * then a kind that is not enabled in code (a mute cannot turn alerting on),
 * then the operator mute. `allowed` is the switch only: whether the row
 * alerts right now also depends on its state (ADR-081 §4, review PR-328 M5).
 */
export type AlertingState = "forced_off" | "off_in_code" | "allowed" | "muted";

/**
 * `null` when the payload does not say whether the server forced alerting
 * off (an older API): the cell then shows the state but offers no button.
 */
export function alertingState(
  detector: Pick<SiteDetector, "alerting_enabled" | "muted" | "forced_off">,
): AlertingState | null {
  if (detector.forced_off === undefined) return null;
  if (detector.forced_off) return "forced_off";
  if (!detector.alerting_enabled && !detector.muted) return "off_in_code";
  if (detector.alerting_enabled) return "allowed";
  return "muted";
}

/** The binding state in which the detector actually sends alerts. */
export const ALERTING_DETECTOR_STATE = "alerting";

/** True only when the switch allows alerting and the row's state is `alerting`. */
export function alertsNow(detector: Pick<SiteDetector, "state">, state: AlertingState): boolean {
  return state === "allowed" && detector.state === ALERTING_DETECTOR_STATE;
}

export const ALERTING_LABELS: Record<AlertingState, string> = {
  forced_off: "Forced off by server",
  off_in_code: "Alerting off",
  allowed: "Alerting allowed",
  muted: "Muted by operator",
};

/** Label of the cell: "Alerting on" only when the row really alerts now. */
export function alertingLabel(
  detector: Pick<SiteDetector, "state">,
  state: AlertingState | null,
): string {
  if (state === null) return "Alerting unknown";
  if (alertsNow(detector, state)) return "Alerting on";
  return ALERTING_LABELS[state];
}

/** Hover and screen-reader explanation, true to the row's current state. */
export function alertingTitle(
  detector: Pick<SiteDetector, "state" | "state_reason">,
  state: AlertingState | null,
): string {
  switch (state) {
    case null:
      return "The server did not say whether alerting is switched off for this detector. Reload after the API update to mute or unmute.";
    case "forced_off":
      return "Alerting is switched off on the server. Only an admin can change this.";
    case "off_in_code":
      return "This detector is not enabled for alerting yet. A mute can only stop alerts; it cannot turn alerting on.";
    case "muted":
      return "An operator muted this detector at this greenhouse. After an unmute it can alert again from the next run, only if it is enabled and the site is within its alert budget.";
    case "allowed": {
      if (alertsNow(detector, state)) {
        return "This detector sends alerts. Muting stops new alerts from the next run for every binding of this detector at this greenhouse.";
      }
      const reason = detector.state_reason ? ` (${detector.state_reason})` : "";
      return `Alerting is allowed, but this binding sends no alerts right now: its state is ${detector.state}${reason}. It starts alerting on its own once it is calibrated and the site is within its alert budget. Muting keeps it from alerting.`;
    }
  }
}

export const DETECTOR_MUTE_HELP_TEXT =
  "Mute and unmute apply to all bindings of this detector at this greenhouse, not only to the row you click. Both take effect at the next detection run.";

/** Plain-words outcome of a mute or unmute, from the server's reply. */
export function muteResultText(result: DetectorMuteResult): string {
  if (result.muted)
    return "Muted. From the next run this detector sends no new alerts until it is unmuted.";
  if (result.forced_off) {
    return "Unmuted, but alerting stays off: it is switched off on the server.";
  }
  if (result.alerting_enabled) {
    return "Unmuted. Alerting can resume from the next run, and only if the site is within its alert budget.";
  }
  return "Unmuted, but alerting stays off: this detector is not enabled for alerting.";
}

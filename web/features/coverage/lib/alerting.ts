import type { DetectorMuteResult, SiteDetector } from "@/features/coverage/api/coverage";

/**
 * What the Alerting cell shows for one detector row. The server switch wins,
 * then a kind that is not enabled in code (a mute cannot turn alerting on),
 * then the operator mute.
 */
export type AlertingState = "forced_off" | "off_in_code" | "on" | "muted";

export function alertingState(
  detector: Pick<SiteDetector, "alerting_enabled" | "muted" | "forced_off">,
): AlertingState {
  if (detector.forced_off) return "forced_off";
  if (!detector.alerting_enabled && !detector.muted) return "off_in_code";
  if (detector.alerting_enabled) return "on";
  return "muted";
}

export const ALERTING_LABELS: Record<AlertingState, string> = {
  forced_off: "Forced off by server",
  off_in_code: "Alerting off",
  on: "Alerting on",
  muted: "Muted by operator",
};

export const ALERTING_TITLES: Record<AlertingState, string> = {
  forced_off: "Alerting is switched off on the server. Only an admin can change this.",
  off_in_code:
    "This detector is not enabled for alerting yet. A mute can only stop alerts; it cannot turn alerting on.",
  on: "This detector sends alerts. Muting stops them for every binding of this detector at this greenhouse.",
  muted:
    "An operator muted this detector at this greenhouse. Unmuting lets it alert again if it is enabled.",
};

export const DETECTOR_MUTE_HELP_TEXT =
  "Mute and unmute apply to all bindings of this detector at this greenhouse, not only to the row you click.";

/** Plain-words outcome of a mute or unmute, from the server's reply. */
export function muteResultText(result: DetectorMuteResult): string {
  if (result.muted) return "Muted. This detector sends no alerts until it is unmuted.";
  if (result.alerting_enabled) return "Unmuted. Alerting is on again.";
  if (result.forced_off) {
    return "Unmuted, but alerting stays off: it is switched off on the server.";
  }
  return "Unmuted, but alerting stays off: this detector is not enabled for alerting.";
}

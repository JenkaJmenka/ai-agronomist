/** Labels and chip severities for drift watch inputs (API vocabulary, not sensor names). */

import type { Severity } from "@/lib/severity";

const KIND_LABELS: Record<string, string> = {
  paired_probes: "Paired probes",
  virtual_sensor: "Predicted from other sensors",
  physics: "Physics consistency",
};

export function kindLabel(kind: string): string {
  return KIND_LABELS[kind] ?? kind;
}

const STATUS_SEVERITY: Record<string, Severity> = {
  armed: "normal",
  shadow: "unclassified",
  derived: "unclassified",
  uncalibrated: "warning",
};

export function statusSeverity(status: string): Severity {
  return STATUS_SEVERITY[status] ?? "unclassified";
}

const ALERT_STATE_SEVERITY: Record<string, Severity> = {
  off: "unclassified",
  eligible: "normal",
  enabled: "normal",
  suspended: "warning",
};

export function alertStateSeverity(state: string): Severity {
  return ALERT_STATE_SEVERITY[state] ?? "unclassified";
}

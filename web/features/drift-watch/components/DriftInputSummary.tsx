"use client";

import { Chip } from "@/components/ui/Chip";
import type { DriftWatchInput } from "@/features/drift-watch/api/driftWatch";
import { formatTs } from "@/features/drift-watch/lib/driftFormat";
import {
  alertStateSeverity,
  kindLabel,
  statusSeverity,
} from "@/features/drift-watch/lib/driftInputStatus";

const DASH = "—";
const BOX_CLASS = "rounded-[var(--radius-card)] border border-border p-3 text-sm";

function falseAlarmText(input: DriftWatchInput): string {
  return input.false_alarm_rate != null ? `${input.false_alarm_rate.toFixed(2)}/mo` : DASH;
}

function detectionText(input: DriftWatchInput): string {
  return input.detection_rate != null ? `${Math.round(input.detection_rate * 100)}%` : DASH;
}

function outOfSampleText(input: DriftWatchInput): string {
  return input.oos_count != null && input.budget != null
    ? `${input.oos_count} of ${input.budget} in 13 weeks`
    : DASH;
}

/** Calibration summary of one drift watch input, shown in the panel (ADR-088 D2, D7). */
export function DriftInputSummary({ input }: { readonly input: DriftWatchInput | null }) {
  if (!input) {
    return (
      <div data-testid="drift-input-summary" className={`${BOX_CLASS} text-text-muted`}>
        Input details are not available.
      </div>
    );
  }

  const rows: ReadonlyArray<readonly [string, string, string]> = [
    ["Kind", kindLabel(input.kind), "summary-kind"],
    ["False alarms/mo", falseAlarmText(input), "summary-far"],
    ["Detection", detectionText(input), "summary-detection"],
    ["Out of sample", outOfSampleText(input), "summary-oos"],
    [
      "Calibrated",
      input.calibrated_at ? formatTs(input.calibrated_at) : DASH,
      "summary-calibrated",
    ],
  ];

  return (
    <div data-testid="drift-input-summary" className={`${BOX_CLASS} space-y-2`}>
      <div className="flex flex-wrap items-center gap-2">
        <span data-testid="summary-status-chip">
          <Chip severity={statusSeverity(input.status)}>{input.status}</Chip>
        </span>
        {input.alert_state ? (
          <span data-testid="summary-alert-state">
            <Chip severity={alertStateSeverity(input.alert_state)}>
              {`alerts: ${input.alert_state}`}
            </Chip>
          </span>
        ) : null}
      </div>
      {input.status_reason ? (
        <p className="text-text-muted" data-testid="input-status-reason">
          {input.status_reason}
        </p>
      ) : null}
      {input.alert_state_reason ? (
        <p className="text-text-muted" data-testid="input-alert-reason">
          {input.alert_state_reason}
        </p>
      ) : null}
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
        {rows.map(([term, value, testId]) => (
          <div key={term} className="contents">
            <dt className="text-text-muted">{term}</dt>
            <dd className="tabular-nums" data-testid={testId}>
              {value}
            </dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

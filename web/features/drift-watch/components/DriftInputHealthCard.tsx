"use client";

import { type ReactNode, useState } from "react";

import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { Chip } from "@/components/ui/Chip";
import { Skeleton } from "@/components/ui/Skeleton";
import type { DriftWatchInput } from "@/features/drift-watch/api/driftWatch";
import {
  alertStateSeverity,
  kindLabel,
  statusSeverity,
} from "@/features/drift-watch/lib/driftInputStatus";

/** Rows shown while the card is collapsed (ADR-088 D7: a 3-row preview). */
const PREVIEW_COUNT = 3;

const DASH = "—";

const COLUMNS = [
  "Channel",
  "Kind",
  "Status",
  "Alert state",
  "False alarms/mo",
  "Detection",
  "Out of sample",
] as const;

interface DriftInputHealthCardProps {
  readonly inputs: readonly DriftWatchInput[];
  readonly isLoading: boolean;
  readonly error: Error | null;
  readonly onOpenInput: (inputId: string) => void;
  /** An input that must be visible (an input-only deep link); expands the card when outside the preview. */
  readonly expandInputId?: string | null;
  /** The input whose panel is open; its row is highlighted. */
  readonly openInputId?: string | null;
}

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

const TH_CLASS = "pb-2 pr-4 text-xs font-semibold uppercase tracking-wide text-text-muted";
const TD_CLASS = "py-2 pr-4 text-sm";

/** Input health card (ADR-088 D7): one row per drift watch input, collapsed to a preview. */
export function DriftInputHealthCard({
  inputs,
  isLoading,
  error,
  onOpenInput,
  expandInputId = null,
  openInputId = null,
}: DriftInputHealthCardProps) {
  const outsidePreview =
    expandInputId != null &&
    inputs.findIndex((input) => input.input_id === expandInputId) >= PREVIEW_COUNT;
  const [expanded, setExpanded] = useState(outsidePreview);
  const [expandedFor, setExpandedFor] = useState<string | null>(
    outsidePreview ? expandInputId : null,
  );
  // Adjust state while rendering when the linked input changes (or the list arrives).
  if (outsidePreview && expandedFor !== expandInputId) {
    setExpandedFor(expandInputId);
    setExpanded(true);
  }

  let body: ReactNode;
  if (error) {
    body = (
      <p role="alert" className="py-4 text-center text-sm text-sev-critical">
        Could not load inputs: {error.message}
      </p>
    );
  } else if (isLoading) {
    body = (
      <div className="space-y-3" data-testid="input-health-loading">
        <Skeleton className="h-10 w-full" />
        <Skeleton className="h-10 w-full" />
      </div>
    );
  } else if (inputs.length === 0) {
    body = <p className="py-6 text-center text-sm text-text-muted">No drift watch inputs found.</p>;
  } else {
    const visible = expanded ? inputs : inputs.slice(0, PREVIEW_COUNT);
    body = (
      <>
        <div className="overflow-x-auto">
          <table className="w-full text-left" data-testid="input-health-table">
            <thead>
              <tr className="border-b border-border">
                {COLUMNS.map((column) => (
                  <th key={column} className={TH_CLASS}>
                    {column}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {visible.map((input) => {
                const open = openInputId != null && input.input_id === openInputId;
                return (
                  <tr
                    key={input.input_id}
                    data-testid="input-health-row"
                    data-input-id={input.input_id}
                    data-open={open ? "true" : undefined}
                    className={`border-b border-border last:border-0 ${open ? "bg-accent-soft" : ""}`}
                  >
                    <td className={TD_CLASS}>
                      <button
                        type="button"
                        data-testid="input-open"
                        className="font-medium text-text hover:text-accent hover:underline"
                        onClick={() => onOpenInput(input.input_id)}
                      >
                        {input.target_channel}
                      </button>
                    </td>
                    <td className={`${TD_CLASS} text-text-muted`}>{kindLabel(input.kind)}</td>
                    <td className={TD_CLASS}>
                      <span data-testid="input-status-chip">
                        <Chip severity={statusSeverity(input.status)}>{input.status}</Chip>
                      </span>
                    </td>
                    <td className={TD_CLASS}>
                      {input.alert_state ? (
                        <span data-testid="input-alert-state">
                          <Chip severity={alertStateSeverity(input.alert_state)}>
                            {input.alert_state}
                          </Chip>
                        </span>
                      ) : (
                        DASH
                      )}
                    </td>
                    <td className={`${TD_CLASS} tabular-nums`} data-testid="input-far">
                      {falseAlarmText(input)}
                    </td>
                    <td className={`${TD_CLASS} tabular-nums`} data-testid="input-detection">
                      {detectionText(input)}
                    </td>
                    <td className={`${TD_CLASS} tabular-nums`} data-testid="input-oos">
                      {outOfSampleText(input)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {inputs.length > PREVIEW_COUNT ? (
          <div className="mt-3">
            <Button
              variant="ghost"
              size="sm"
              data-testid="input-health-expand"
              aria-expanded={expanded}
              onClick={() => setExpanded((value) => !value)}
            >
              {expanded ? "Show fewer" : `Show all ${inputs.length} inputs`}
            </Button>
          </div>
        ) : null}
      </>
    );
  }

  return (
    <div data-testid="input-health-card">
      <Card title="Input health">{body}</Card>
    </div>
  );
}

"use client";

import { Button } from "@/components/ui/Button";
import { TwoStepConfirm } from "@/components/ui/TwoStepConfirm";
import type { SiteDetector } from "@/features/coverage/api/coverage";
import { useDetectorMute } from "@/features/coverage/hooks/useCoverage";
import {
  ALERTING_LABELS,
  ALERTING_TITLES,
  alertingState,
  muteResultText,
} from "@/features/coverage/lib/alerting";
import { useOperatorId } from "@/lib/SessionOperatorContext";

interface DetectorAlertingCellProps {
  readonly detector: SiteDetector;
  readonly tenant: string;
  readonly gh: string;
}

/**
 * Alerting state of one detector row plus the mute control. Mute only: the
 * operator can stop alerts, never turn on a kind that code or the server keeps off.
 */
export function DetectorAlertingCell({ detector, tenant, gh }: DetectorAlertingCellProps) {
  const operatorId = useOperatorId();
  const mute = useDetectorMute(tenant, gh);
  const state = alertingState(detector);
  const testId = `detector-mute-${detector.detector_id}-${detector.binding_key}`;

  function send(muted: boolean) {
    mute.mutate({
      gh,
      tenant_id: tenant,
      detector_id: detector.detector_id,
      muted,
      operator_id: operatorId,
    });
  }

  return (
    <div className="space-y-2">
      <span
        data-testid="detector-alerting"
        data-state={state}
        title={ALERTING_TITLES[state]}
        className={state === "on" ? "" : "text-text-muted"}
      >
        {ALERTING_LABELS[state]}
      </span>
      {state === "forced_off" ? null : <span className="sr-only">{ALERTING_TITLES[state]}</span>}
      {state === "forced_off" ? (
        <span className="block text-xs text-text-muted" data-testid="detector-forced-off-note">
          Locked: {ALERTING_TITLES.forced_off}
        </span>
      ) : null}
      {state === "on" ? (
        <TwoStepConfirm
          testId={testId}
          triggerLabel="Mute alerting"
          confirmLabel="Mute alerting"
          warning={`Stop alerts from ${detector.detector_id} at this greenhouse? This applies to all bindings of this detector until an operator unmutes it.`}
          isBusy={mute.isPending}
          onConfirm={() => send(true)}
        />
      ) : null}
      {state === "muted" ? (
        <Button
          variant="secondary"
          size="sm"
          disabled={mute.isPending}
          onClick={() => send(false)}
          data-testid={`${testId}-unmute`}
        >
          {mute.isPending ? "Working…" : "Unmute"}
        </Button>
      ) : null}
      {mute.isSuccess ? (
        <p role="status" className="text-xs text-sev-normal" data-testid="detector-mute-result">
          {muteResultText(mute.data)}
        </p>
      ) : null}
      {mute.isError ? (
        <p role="alert" className="text-xs text-sev-critical" data-testid="detector-mute-error">
          {mute.error.message}
        </p>
      ) : null}
    </div>
  );
}

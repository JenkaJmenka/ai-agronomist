"use client";

import { TwoStepConfirm } from "@/components/ui/TwoStepConfirm";
import type { SiteDetector } from "@/features/coverage/api/coverage";
import { useDetectorMute } from "@/features/coverage/hooks/useCoverage";
import {
  alertingLabel,
  alertingState,
  alertingTitle,
  alertsNow,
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
 * operator can stop alerts, never turn on a kind that code or the server
 * keeps off. "Alerting on" only when the row alerts right now; a row whose
 * switch allows alerting but that is still calibrating or in shadow says so
 * (review PR-328 M5). Mute and unmute both need two clicks (web/AGENTS.md).
 */
export function DetectorAlertingCell({ detector, tenant, gh }: DetectorAlertingCellProps) {
  const operatorId = useOperatorId();
  const mute = useDetectorMute(tenant, gh);
  const state = alertingState(detector);
  const title = alertingTitle(detector, state);
  const testId = `detector-mute-${detector.detector_id}-${detector.binding_key}`;
  const subject = `detector ${detector.detector_id}, binding ${detector.binding_key}`;
  const isOn = state !== null && alertsNow(detector, state);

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
        data-state={state ?? "unknown"}
        title={title}
        className={isOn ? "" : "text-text-muted"}
      >
        {alertingLabel(detector, state)}
      </span>
      {state === "allowed" && !isOn ? (
        <span className="block text-xs text-text-muted" data-testid="detector-alerting-now">
          Not alerting now: {detector.state}
        </span>
      ) : null}
      {state === "forced_off" ? null : <span className="sr-only">{title}</span>}
      {state === "forced_off" ? (
        <span className="block text-xs text-text-muted" data-testid="detector-forced-off-note">
          Locked: {title}
        </span>
      ) : null}
      {state === "allowed" ? (
        <TwoStepConfirm
          testId={testId}
          subject={subject}
          triggerLabel="Mute alerting"
          confirmLabel="Mute alerting"
          warning={`Stop alerts from ${detector.detector_id} at this greenhouse? From the next run this applies to all bindings of this detector until an operator unmutes it.`}
          isBusy={mute.isPending}
          onConfirm={() => send(true)}
        />
      ) : null}
      {state === "muted" ? (
        <TwoStepConfirm
          testId={`${testId}-unmute`}
          subject={subject}
          triggerLabel="Unmute"
          confirmLabel="Unmute"
          warning={`Let ${detector.detector_id} alert again at this greenhouse? This applies to all bindings of this detector. Alerting can resume from the next run, only if it is enabled and the site is within its alert budget.`}
          isBusy={mute.isPending}
          onConfirm={() => send(false)}
        />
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

"use client";

import { TwoStepConfirm } from "@/components/ui/TwoStepConfirm";
import { FIELD_CLASS } from "@/features/coverage/components/FieldSelect";
import { useStartMappingRun } from "@/features/coverage/hooks/useMappingRuns";
import { plainMappingError } from "@/features/coverage/lib/mapping-errors";

export const EGRESS_TEXT =
  "Sends channel names and summary statistics of this greenhouse to the AI provider. Nothing changes until you confirm.";

interface MappingRunControlProps {
  readonly tenant: string;
  readonly gh: string;
  readonly operatorId: string;
  readonly onOperatorChange: (value: string) => void;
  /** The newest run is pending: no second run. */
  readonly isPending: boolean;
  /** Unclassified channels one run covers (ADR-057 D3); no text when null. */
  readonly packItemCap?: number | null;
}

/** Operator id (shared with the proposal actions) and the two-step "Suggest roles (AI)" start. */
export function MappingRunControl({
  tenant,
  gh,
  operatorId,
  onOperatorChange,
  isPending,
  packItemCap,
}: MappingRunControlProps) {
  const mutation = useStartMappingRun(tenant, gh);
  const hasOperator = operatorId.trim().length > 0;

  function start() {
    // An armed confirm does not re-check: gate here as well.
    if (!hasOperator || isPending) return;
    mutation.mutate({ tenant, gh, operator_id: operatorId.trim() });
  }

  return (
    <div className="space-y-3">
      <label className="block max-w-xs text-xs font-semibold uppercase tracking-wide text-text-muted">
        Operator id (required)
        <input
          type="text"
          data-testid="mapping-operator"
          className={FIELD_CLASS}
          value={operatorId}
          required
          maxLength={255}
          onChange={(e) => onOperatorChange(e.target.value)}
        />
      </label>
      <p className="text-sm text-text-muted" data-testid="mapping-egress">
        {EGRESS_TEXT}
      </p>
      {typeof packItemCap === "number" ? (
        <p className="text-sm text-text-muted" data-testid="mapping-run-cap">
          Each run covers up to {packItemCap} unclassified channels.
        </p>
      ) : null}
      <TwoStepConfirm
        testId="mapping-start"
        triggerLabel="Suggest roles (AI)"
        triggerVariant="primary"
        confirmLabel="Send to the AI provider"
        warning={EGRESS_TEXT}
        disabled={!hasOperator || isPending}
        isBusy={mutation.isPending}
        onConfirm={start}
      />
      {!hasOperator ? (
        <p className="text-xs text-text-muted">Enter your operator id to ask for suggestions.</p>
      ) : null}
      {mutation.isError ? (
        <p role="alert" className="text-sm text-sev-critical" data-testid="mapping-start-error">
          {plainMappingError(mutation.error.message)}
        </p>
      ) : null}
    </div>
  );
}

"use client";

import { TwoStepConfirm } from "@/components/ui/TwoStepConfirm";
import { useStartMappingRun } from "@/features/coverage/hooks/useMappingRuns";
import { plainMappingError } from "@/features/coverage/lib/mapping-errors";
import { useOperatorId } from "@/lib/SessionOperatorContext";

export const EGRESS_TEXT =
  "Sends channel names and summary statistics of this greenhouse to the AI provider. Nothing changes until you confirm.";

interface MappingRunControlProps {
  readonly tenant: string;
  readonly gh: string;
  /** The newest run is pending: no second run. */
  readonly isPending: boolean;
  /** Unclassified channels one run covers (ADR-057 D3); no text when null. */
  readonly packItemCap?: number | null;
}

/** The two-step "Suggest roles (AI)" start; the run is recorded under the signed-in user. */
export function MappingRunControl({ tenant, gh, isPending, packItemCap }: MappingRunControlProps) {
  const mutation = useStartMappingRun(tenant, gh);
  const operatorId = useOperatorId();

  function start() {
    // An armed confirm does not re-check: gate here as well.
    if (isPending) return;
    mutation.mutate({ tenant, gh, operator_id: operatorId });
  }

  return (
    <div className="space-y-3">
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
        disabled={isPending}
        isBusy={mutation.isPending}
        onConfirm={start}
      />
      {mutation.isError ? (
        <p role="alert" className="text-sm text-sev-critical" data-testid="mapping-start-error">
          {plainMappingError(mutation.error.message)}
        </p>
      ) : null}
    </div>
  );
}

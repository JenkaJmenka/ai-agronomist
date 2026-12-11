import { TwoStepConfirm } from "@/components/ui/TwoStepConfirm";
import type { DeclarationAction, SiteChannel } from "@/features/coverage/api/coverage";

interface DeclarationActionsProps {
  readonly channel: SiteChannel;
  /** Save is blocked while the descriptor or operator id is invalid. */
  readonly canSave: boolean;
  /** Reset and removal need only the operator id. */
  readonly hasOperator: boolean;
  readonly isBusy: boolean;
  readonly onAction: (action: DeclarationAction) => void;
}

/** Each committing action arms on the first click and sends only on the second. */
export function DeclarationActions({
  channel,
  canSave,
  hasOperator,
  isBusy,
  onAction,
}: DeclarationActionsProps) {
  return (
    <div className="space-y-3">
      <TwoStepConfirm
        testId="action-declare"
        triggerLabel="Save role"
        triggerVariant="primary"
        confirmLabel="Save role"
        warning="Save this descriptor for the channel? It stays until an operator changes or resets it."
        disabled={!canSave}
        isBusy={isBusy}
        onConfirm={() => onAction("declare")}
      />
      {channel.declared_by === "operator" ? (
        <TwoStepConfirm
          testId="action-reset"
          triggerLabel="Return to automatic"
          confirmLabel="Return to automatic"
          warning="Drop the operator's descriptor and use the automatic one again?"
          disabled={!hasOperator}
          isBusy={isBusy}
          onConfirm={() => onAction("reset")}
        />
      ) : null}
      {channel.status === "suspect" ? (
        <TwoStepConfirm
          testId="action-confirm-absent"
          triggerLabel="Confirm sensor removed"
          confirmLabel="Confirm sensor removed"
          warning="Mark this sensor as removed? It stays absent until it is measured again."
          disabled={!hasOperator}
          isBusy={isBusy}
          onConfirm={() => onAction("confirm_absent")}
        />
      ) : null}
    </div>
  );
}

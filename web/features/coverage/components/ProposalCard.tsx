"use client";

import { Button } from "@/components/ui/Button";
import { TwoStepConfirm } from "@/components/ui/TwoStepConfirm";
import type { SiteChannel } from "@/features/coverage/api/coverage";
import type { MappingProposal, MappingRun } from "@/features/coverage/api/mapping";
import { ConfidenceChip } from "@/features/coverage/components/ConfidenceChip";
import { useDecideProposal } from "@/features/coverage/hooks/useMappingRuns";
import { plainMappingError } from "@/features/coverage/lib/mapping-errors";
import { resolveEvidenceRefs } from "@/features/coverage/lib/mapping-refs";
import { displayKey } from "@/features/coverage/lib/vocabulary";

export const NOT_APPLIED_LABEL = "AI suggestion — not applied";

const DECIDED_TEXT: ReadonlyMap<string, string> = new Map([
  ["confirmed", "Confirmed"],
  ["rejected", "Rejected"],
  ["superseded", "Replaced by another decision for this channel"],
]);

const UNGROUNDED = "ungrounded_output:";

interface ProposalCardProps {
  readonly proposal: MappingProposal;
  readonly run: MappingRun;
  readonly channels: readonly SiteChannel[] | undefined;
  readonly operatorId: string;
  readonly tenant: string;
  readonly gh: string;
  readonly onEdit: (proposal: MappingProposal) => void;
}

/** The model's own reason is shown as plain text; a failed check is named in words. */
function reasonText(reason: string | null | undefined): string {
  if (!reason) return "No reason given.";
  if (reason.startsWith(UNGROUNDED)) {
    return `The suggestion did not pass the checks (${reason.slice(UNGROUNDED.length)}).`;
  }
  return reason;
}

function Field({ label, value }: { readonly label: string; readonly value: string }) {
  return (
    <div>
      <dt className="text-xs font-semibold uppercase tracking-wide text-text-muted">{label}</dt>
      <dd className="text-sm">{value}</dd>
    </div>
  );
}

/** One proposal of the newest run with its evidence and decision actions. */
export function ProposalCard({
  proposal,
  run,
  channels,
  operatorId,
  tenant,
  gh,
  onEdit,
}: ProposalCardProps) {
  const mutation = useDecideProposal(tenant, gh);
  const id = proposal.id;
  const unknown = proposal.status === "unknown";
  const open = proposal.status === "proposed" || unknown;
  const hasOperator = operatorId.trim().length > 0;
  const refs = resolveEvidenceRefs(proposal.evidence_refs, run, channels);

  function decide(decision: "confirm" | "reject") {
    if (!hasOperator) return;
    mutation.mutate({
      tenant,
      gh,
      proposal_id: id,
      operator_id: operatorId.trim(),
      decision,
      role: null,
      quantity: null,
      unit: null,
      location: null,
    });
  }

  return (
    <li
      data-testid={`proposal-${id}`}
      data-status={proposal.status}
      className="space-y-3 rounded-[var(--radius-control)] border border-border p-3"
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-semibold" data-testid="proposal-channel">
          {displayKey(proposal.channel_key)}
        </span>
        <span className="text-xs text-text-muted" data-testid="proposal-not-applied">
          {NOT_APPLIED_LABEL}
        </span>
        {!unknown && proposal.confidence ? <ConfidenceChip level={proposal.confidence} /> : null}
      </div>

      {unknown ? (
        <div data-testid="proposal-unknown">
          <p className="text-sm font-semibold">Cannot tell</p>
          <p className="text-sm text-text-muted" data-testid="proposal-unknown-reason">
            {reasonText(proposal.unknown_reason)}
          </p>
        </div>
      ) : (
        <dl className="grid grid-cols-2 gap-2 md:grid-cols-4" data-testid="proposal-descriptor">
          <Field label="Role" value={displayKey(proposal.role ?? "—")} />
          <Field label="Quantity" value={displayKey(proposal.quantity ?? "none")} />
          <Field label="Unit" value={proposal.unit ?? "unknown"} />
          <Field label="Location" value={proposal.location ?? "not given"} />
        </dl>
      )}

      {refs.length > 0 ? (
        <p className="text-xs text-text-muted" data-testid="proposal-evidence">
          Based on:{" "}
          {refs.map((r, i) => (
            <span key={r.ref} data-testid="proposal-evidence-ref">
              {i > 0 ? ", " : ""}
              {r.channelKey ? displayKey(r.channelKey) : "other channel"}
            </span>
          ))}
        </p>
      ) : null}

      {open ? (
        <div className="flex flex-wrap items-start gap-2">
          {unknown ? null : (
            <TwoStepConfirm
              testId={`proposal-confirm-${id}`}
              triggerLabel="Confirm"
              triggerVariant="primary"
              confirmLabel="Confirm"
              warning="Apply this role to the channel? The per-site checks use it from their next run."
              disabled={!hasOperator}
              isBusy={mutation.isPending}
              onConfirm={() => decide("confirm")}
            />
          )}
          <Button
            variant="secondary"
            data-testid={`proposal-edit-${id}`}
            disabled={mutation.isPending}
            onClick={() => onEdit(proposal)}
          >
            {unknown ? "Set manually" : "Edit and confirm"}
          </Button>
          <TwoStepConfirm
            testId={`proposal-reject-${id}`}
            triggerLabel="Reject"
            confirmLabel="Reject"
            warning="Reject this suggestion? The channel stays as it is."
            disabled={!hasOperator}
            isBusy={mutation.isPending}
            onConfirm={() => decide("reject")}
          />
        </div>
      ) : (
        <p className="text-sm text-text-muted" data-testid="proposal-decided">
          {DECIDED_TEXT.get(proposal.status) ?? proposal.status}
        </p>
      )}

      {open && !hasOperator ? (
        <p className="text-xs text-text-muted">
          Enter your operator id above to confirm or reject.
        </p>
      ) : null}
      {mutation.isError ? (
        <p role="alert" className="text-sm text-sev-critical" data-testid="proposal-error">
          {plainMappingError(mutation.error.message)}
        </p>
      ) : null}
    </li>
  );
}

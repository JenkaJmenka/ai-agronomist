"use client";

import { useState } from "react";

import { TwoStepConfirm } from "@/components/ui/TwoStepConfirm";
import type { DecisionRequest } from "@/features/kb-review/hooks/useKbChunk";

export const NOTE_MAX_LENGTH = 1000;

interface DecisionActionsProps {
  /** The text_hash of the chunk exactly as the pane displays it. */
  readonly textHash: string;
  readonly onDecide: (request: DecisionRequest) => void;
  readonly isBusy: boolean;
}

const FIELD_CLASS =
  "mt-1 block w-full rounded-[var(--radius-control)] border border-border-strong bg-bg-elevated px-2 py-1.5 text-sm text-text";

/**
 * Approve and Reject, each a two-step action (first click arms, second
 * fires). Reject needs a non-blank reason: while it is blank the action
 * cannot be armed, and clearing the reason after arming disarms it.
 */
export function DecisionActions({ textHash, onDecide, isBusy }: DecisionActionsProps) {
  const [approveNote, setApproveNote] = useState("");
  const [rejectReason, setRejectReason] = useState("");
  const isReasonBlank = rejectReason.trim() === "";

  return (
    <div className="grid gap-4 sm:grid-cols-2" data-testid="kb-decision-actions">
      <div className="space-y-2">
        <label className="block text-sm">
          <span className="font-medium">Note (optional)</span>
          <textarea
            value={approveNote}
            onChange={(event) => setApproveNote(event.target.value)}
            maxLength={NOTE_MAX_LENGTH}
            rows={2}
            className={FIELD_CLASS}
            data-testid="kb-approve-note"
          />
        </label>
        <TwoStepConfirm
          triggerLabel="Approve"
          triggerVariant="primary"
          warning="Approve this text as you read it? Your decision is recorded with your sign-in."
          confirmLabel="Confirm approve"
          isBusy={isBusy}
          onConfirm={() => onDecide({ decision: "approve", textHash, note: approveNote })}
          testId="kb-approve"
        />
      </div>
      <div className="space-y-2">
        <label className="block text-sm">
          <span className="font-medium">Reason for rejecting (required)</span>
          <textarea
            value={rejectReason}
            onChange={(event) => setRejectReason(event.target.value)}
            maxLength={NOTE_MAX_LENGTH}
            rows={2}
            className={FIELD_CLASS}
            data-testid="kb-reject-reason"
          />
        </label>
        <TwoStepConfirm
          // Remounting on a blank reason drops an armed confirm step.
          key={isReasonBlank ? "reject-blank" : "reject-ready"}
          triggerLabel="Reject"
          warning="Reject this text? Your reason and your sign-in are recorded."
          confirmLabel="Confirm reject"
          isBusy={isBusy}
          disabled={isReasonBlank}
          onConfirm={() => {
            if (isReasonBlank) return;
            onDecide({ decision: "reject", textHash, note: rejectReason });
          }}
          testId="kb-reject"
        />
      </div>
    </div>
  );
}

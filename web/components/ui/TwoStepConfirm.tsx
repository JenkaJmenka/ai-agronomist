"use client";

import { type ReactNode, useState } from "react";

import { Button } from "@/components/ui/Button";

interface TwoStepConfirmProps {
  /** Label of the initial trigger button. */
  readonly triggerLabel: string;
  /** Warning shown in the confirm step. */
  readonly warning: ReactNode;
  /** Label of the destructive confirm button. */
  readonly confirmLabel: string;
  readonly onConfirm: () => void;
  readonly isBusy?: boolean;
  readonly disabled?: boolean;
  readonly triggerVariant?: "primary" | "secondary";
  /** Test-id prefix: `{testId}-trigger`, `{testId}-confirm`, `{testId}-cancel`. */
  readonly testId: string;
  /**
   * What the action acts on, when several of the same control share a page
   * (one per table row). Appended to each button's accessible name, after
   * its visible label, so a screen reader can tell the rows apart.
   */
  readonly subject?: string;
}

function accessibleName(label: string, subject: string | undefined): string | undefined {
  return subject ? `${label}: ${subject}` : undefined;
}

/**
 * Two-step destructive confirm (plan §8 P4 gate): the first click arms the
 * action and shows the warning; only the explicit second click fires it.
 */
export function TwoStepConfirm({
  triggerLabel,
  warning,
  confirmLabel,
  onConfirm,
  isBusy = false,
  disabled = false,
  triggerVariant = "secondary",
  testId,
  subject,
}: TwoStepConfirmProps) {
  const [isArmed, setIsArmed] = useState(false);

  if (!isArmed) {
    return (
      <Button
        variant={triggerVariant}
        disabled={disabled || isBusy}
        onClick={() => setIsArmed(true)}
        aria-label={accessibleName(triggerLabel, subject)}
        data-testid={`${testId}-trigger`}
      >
        {triggerLabel}
      </Button>
    );
  }

  return (
    <div
      className="space-y-3 rounded-[var(--radius-control)] border border-sev-critical/40 bg-sev-critical/5 p-3"
      role="alertdialog"
      aria-label={accessibleName(confirmLabel, subject) ?? confirmLabel}
    >
      <p className="text-sm text-sev-critical">{warning}</p>
      <div className="flex gap-2">
        <Button
          variant="primary"
          className="bg-sev-critical"
          disabled={isBusy}
          onClick={() => {
            onConfirm();
            setIsArmed(false);
          }}
          aria-label={isBusy ? undefined : accessibleName(confirmLabel, subject)}
          data-testid={`${testId}-confirm`}
        >
          {isBusy ? "Working…" : confirmLabel}
        </Button>
        <Button
          variant="secondary"
          disabled={isBusy}
          onClick={() => setIsArmed(false)}
          aria-label={accessibleName("Cancel", subject)}
          data-testid={`${testId}-cancel`}
        >
          Cancel
        </Button>
      </div>
    </div>
  );
}

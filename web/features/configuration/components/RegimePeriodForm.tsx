"use client";

import { useRef, useState } from "react";

import { TwoStepConfirm } from "@/components/ui/TwoStepConfirm";
import type {
  RegimeKind,
  RegimePeriod,
  RegimePeriodInput,
} from "@/features/configuration/api/regimePeriods";
import { kindLabel, validatePeriodDraft } from "@/features/configuration/lib/regimePeriods";

const KIND_OPTIONS: readonly { readonly kind: RegimeKind; readonly help: string }[] = [
  {
    kind: "empty",
    help: "Empty greenhouse: no crop and nothing should be running. Activity in the house is reported.",
  },
  {
    kind: "no_crop",
    help: "No crop: the house may be heated, lit or aired. Activity is not reported.",
  },
];

const SAVE_WARNING =
  "Saving re-runs the checks for these dates in the background. Episodes of the crop checks that start inside the period are removed, together with feedback given on them.";
const DELETE_WARNING =
  "Deleting re-runs the checks for these dates; the crop checks report them again.";

const INPUT_CLASS =
  "rounded-[var(--radius-control)] border border-border-strong bg-bg-elevated px-3 py-2 text-sm disabled:opacity-50";

interface RegimePeriodFormProps {
  /** The period being edited, or null to add one. */
  readonly initial: RegimePeriod | null;
  readonly onSubmit: (input: RegimePeriodInput) => void;
  /** Only when editing. */
  readonly onDelete?: () => void;
  readonly isBusy: boolean;
  /** Server error text of the last save or delete. */
  readonly error: string | null;
}

/** Kind and dates of one regime period (ADR-102 D11); save and delete are two-step. */
export function RegimePeriodForm({
  initial,
  onSubmit,
  onDelete,
  isBusy,
  error,
}: RegimePeriodFormProps) {
  const [kind, setKind] = useState<RegimeKind>(initial?.kind === "no_crop" ? "no_crop" : "empty");
  const [startDate, setStartDate] = useState(initial?.start_date ?? "");
  const [endDate, setEndDate] = useState(initial?.end_date ?? "");
  const [noEnd, setNoEnd] = useState(initial !== null && !initial.end_date);
  const [touched, setTouched] = useState(initial !== null);

  const [nativeError, setNativeError] = useState<string | null>(null);
  const startRef = useRef<HTMLInputElement>(null);
  const endRef = useRef<HTMLInputElement>(null);

  const validation =
    validatePeriodDraft({ start_date: startDate, end_date: endDate, noEnd }) ?? nativeError;

  function submit() {
    setTouched(true);
    // The browser's own date checks too (an unparsable or out-of-range date).
    const invalidInput = [startRef.current, noEnd ? null : endRef.current].find(
      (input) => input && !input.checkValidity(),
    );
    if (invalidInput) {
      setNativeError(invalidInput.validationMessage || "Enter a valid date.");
      return;
    }
    if (validation) return;
    onSubmit({ kind, start_date: startDate, end_date: noEnd ? null : endDate });
  }

  return (
    <form
      className="space-y-4"
      data-testid="regime-period-form"
      onSubmit={(event) => event.preventDefault()}
      onChange={() => {
        setTouched(true);
        setNativeError(null);
      }}
    >
      <fieldset className="space-y-2">
        <legend className="mb-1 text-sm font-medium text-text-muted">Kind</legend>
        {KIND_OPTIONS.map((option) => (
          <label key={option.kind} className="flex items-start gap-2 text-sm">
            <input
              type="radio"
              name="regime-kind"
              value={option.kind}
              checked={kind === option.kind}
              onChange={() => setKind(option.kind)}
              data-testid={`regime-kind-${option.kind}`}
              className="mt-1"
            />
            <span>
              <span className="font-medium">{kindLabel(option.kind)}</span>
              <span className="block text-xs text-text-muted">{option.help}</span>
            </span>
          </label>
        ))}
      </fieldset>

      <div className="flex flex-wrap gap-4">
        <label className="flex flex-col gap-1 text-sm">
          <span className="font-medium text-text-muted">Start date</span>
          <input
            type="date"
            className={INPUT_CLASS}
            value={startDate}
            ref={startRef}
            onChange={(event) => setStartDate(event.target.value)}
            data-testid="regime-start"
          />
        </label>
        <label className="flex flex-col gap-1 text-sm">
          <span className="font-medium text-text-muted">End date</span>
          <input
            type="date"
            className={INPUT_CLASS}
            value={endDate}
            disabled={noEnd}
            ref={endRef}
            onChange={(event) => setEndDate(event.target.value)}
            data-testid="regime-end"
          />
        </label>
      </div>

      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={noEnd}
          onChange={(event) => setNoEnd(event.target.checked)}
          data-testid="regime-no-end"
        />
        No end date yet
      </label>

      {touched && validation ? (
        <p role="alert" className="text-sm text-sev-critical" data-testid="regime-form-validation">
          {validation}
        </p>
      ) : null}
      {error ? (
        <p role="alert" className="text-sm text-sev-critical" data-testid="regime-form-error">
          {error}
        </p>
      ) : null}

      <div className="flex flex-wrap items-start gap-3">
        <TwoStepConfirm
          testId="regime-save"
          triggerLabel="Save period"
          confirmLabel="Confirm save"
          warning={SAVE_WARNING}
          triggerVariant="primary"
          isBusy={isBusy}
          onConfirm={submit}
        />
        {initial && onDelete ? (
          <TwoStepConfirm
            testId="regime-delete"
            triggerLabel="Delete period"
            confirmLabel="Confirm delete"
            warning={DELETE_WARNING}
            isBusy={isBusy}
            onConfirm={onDelete}
          />
        ) : null}
      </div>
    </form>
  );
}

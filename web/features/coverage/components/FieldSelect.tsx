import type { SelectOption } from "@/features/coverage/lib/vocabulary";

interface FieldSelectProps {
  readonly label: string;
  readonly value: string;
  readonly options: readonly SelectOption[];
  readonly onChange: (value: string) => void;
  readonly disabled?: boolean;
  readonly testId: string;
}

export const FIELD_CLASS =
  "mt-1 block w-full rounded-[var(--radius-control)] border border-border-strong bg-bg-elevated px-2 py-1.5 text-sm text-text disabled:opacity-50";

/** Labelled native select (keyboard and screen-reader friendly inside the sheet). */
export function FieldSelect({
  label,
  value,
  options,
  onChange,
  disabled = false,
  testId,
}: FieldSelectProps) {
  return (
    <label className="block text-xs font-semibold uppercase tracking-wide text-text-muted">
      {label}
      <select
        data-testid={testId}
        className={FIELD_CLASS}
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
      >
        {options.map((o) => (
          <option key={o.value} value={o.value} disabled={o.disabled}>
            {o.label}
          </option>
        ))}
      </select>
    </label>
  );
}

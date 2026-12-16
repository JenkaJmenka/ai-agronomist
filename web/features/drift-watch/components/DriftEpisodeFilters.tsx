"use client";

import type { DriftShow, InputFilterOption } from "@/features/drift-watch/lib/driftEpisodeFilter";

interface DriftEpisodeFiltersProps {
  readonly show: DriftShow;
  readonly inputId: string | null;
  readonly options: readonly InputFilterOption[];
  readonly onShowChange: (show: DriftShow) => void;
  readonly onInputChange: (inputId: string | null) => void;
}

const SHOW_BUTTONS: readonly { value: DriftShow; label: string }[] = [
  { value: "ongoing", label: "Ongoing" },
  { value: "all", label: "All" },
];

/** Header controls of the episodes card (ADR-088 D6): ongoing/all and the input filter. */
export function DriftEpisodeFilters({
  show,
  inputId,
  options,
  onShowChange,
  onInputChange,
}: DriftEpisodeFiltersProps) {
  // A filtered id with no option is shown as such, not as "All inputs" (ADR-089 D3).
  const unknownInput =
    inputId != null && !options.some((option) => option.value === inputId) ? inputId : null;
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs">
      <fieldset className="flex items-center gap-1" data-testid="filter-show">
        <legend className="sr-only">Episodes shown</legend>
        {SHOW_BUTTONS.map(({ value, label }) => (
          <button
            key={value}
            type="button"
            aria-pressed={show === value}
            data-testid={`filter-show-${value}`}
            onClick={() => onShowChange(value)}
            className={`rounded border px-2 py-1 ${show === value ? "border-accent bg-accent-soft text-text" : "border-border text-text-muted hover:text-text"}`}
          >
            {label}
          </button>
        ))}
      </fieldset>
      <select
        aria-label="Input"
        data-testid="filter-input"
        value={inputId ?? ""}
        onChange={(event) => onInputChange(event.target.value === "" ? null : event.target.value)}
        className="rounded border border-border bg-bg-elevated px-2 py-1 text-text"
      >
        <option value="">All inputs</option>
        {unknownInput ? (
          <option value={unknownInput} disabled data-testid="filter-input-unknown">
            {`Unknown input (${unknownInput})`}
          </option>
        ) : null}
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </div>
  );
}

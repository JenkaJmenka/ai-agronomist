/** Pure helpers for greenhouse regime periods (ADR-107 D2, D11). Dates are ISO `YYYY-MM-DD`. */

const KIND_LABELS: Readonly<Record<string, string>> = {
  empty: "Empty greenhouse",
  no_crop: "No crop",
};

export function kindLabel(kind: string): string {
  return KIND_LABELS[kind] ?? kind.replace(/_/g, " ");
}

/** "2026-01-05 – 2026-01-20", or "2026-01-05 – open" for a period with no end. */
export function formatPeriod(start: string, end: string | null | undefined): string {
  return `${start} – ${end ? end : "open"}`;
}

export interface PeriodDraft {
  readonly start_date: string;
  readonly end_date: string;
  /** "No end date yet" is ticked: the end field is ignored. */
  readonly noEnd: boolean;
}

/** The validation text for a draft, or null when it can be saved. Past dates are allowed. */
export function validatePeriodDraft(draft: PeriodDraft): string | null {
  if (!draft.start_date) return "A start date is required.";
  if (draft.noEnd) return null;
  if (!draft.end_date) return "Set an end date or tick 'No end date yet'.";
  // ISO dates compare as strings.
  if (draft.end_date < draft.start_date) return "The end date is before the start date.";
  return null;
}

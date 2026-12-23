/** Pure formatting of stored detector evidence (ADR-099 D6). No detector id, no unit. */

const EM_DASH = "—";

const numberFormat = new Intl.NumberFormat("en-US", {
  maximumFractionDigits: 3,
  useGrouping: false,
});

/** A number with up to 3 decimals (trailing zeros dropped); an em dash for null or non-finite. */
export function formatNumber(value: number | null): string {
  if (value === null || !Number.isFinite(value)) return EM_DASH;
  const text = numberFormat.format(value);
  // Intl renders a tiny negative as "-0"; a reader sees no sign there.
  return text === "-0" ? "0" : text;
}

/** A share (0..1) as a whole percentage; an em dash for null or non-finite. */
export function formatShare(value: number | null): string {
  if (value === null || !Number.isFinite(value)) return EM_DASH;
  return `${Math.round(value * 100)}%`;
}

/** The alert limits median -/+ k * scale; null when any input is null. */
export function alertLimits(
  median: number | null,
  scale: number | null,
  k: number | null,
): { readonly lower: number; readonly upper: number } | null {
  if (median === null || scale === null || k === null) return null;
  return { lower: median - k * scale, upper: median + k * scale };
}

/** A fact key as a label: underscores as spaces, first letter upper case. No lookup table. */
export function factLabel(key: string): string {
  const spaced = key.replace(/_/g, " ").trim();
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

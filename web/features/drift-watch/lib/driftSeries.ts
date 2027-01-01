/** Stable key shared by a chart ribbon and its episode table row. */
export function episodeKey(inputId: string, direction: string, firstDetectedTs: string): string {
  return `${inputId}|${direction}|${Date.parse(firstDetectedTs)}`;
}

/**
 * Human-readable drift direction word.
 * "+" → "upward", "-" → "downward".
 * Used in the episodes table (aria-label) and the drift info card text
 * so both surfaces agree on the same vocabulary.
 */
export function directionWord(direction: string): "upward" | "downward" {
  return direction === "+" ? "upward" : "downward";
}

export function bandLabel(
  label: string | null | undefined,
): "confirmed_drift" | "false_alarm" | "unlabelled" {
  return label === "confirmed_drift" || label === "false_alarm" ? label : "unlabelled";
}

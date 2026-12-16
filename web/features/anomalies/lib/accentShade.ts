/** Accent share of the fill per shade level 1..4 (level 0 has no fill). */
export const LEVEL_PERCENT = [0, 25, 45, 70, 95] as const;

/**
 * Fill of a shade level >= 1: accent mixed into transparent (ADR-080 §5).
 * Levels above 4 use the level-4 share. Callers handle level <= 0 themselves.
 */
export function accentShade(level: number): string {
  const percent = LEVEL_PERCENT[Math.min(4, level)];
  return `color-mix(in srgb, var(--accent) ${percent}%, transparent)`;
}

/** Pure geometry for the 13-week deviation sparkline (ADR-088 D4). No DOM. */

export interface SparklinePoint {
  readonly ts: string;
  readonly value: number | null | undefined;
}

export interface SparklineWindow {
  readonly startMs: number;
  readonly endMs: number;
}

const round = (n: number): number => Math.round(n * 100) / 100;

/** min..max of the finite values, widened so 0 is always inside; null without a finite value. */
function valueRange(points: readonly SparklinePoint[]): { lo: number; hi: number } | null {
  let lo = 0;
  let hi = 0;
  let any = false;
  for (const p of points) {
    const v = p.value;
    if (v == null || !Number.isFinite(v)) continue;
    any = true;
    if (v < lo) lo = v;
    if (v > hi) hi = v;
  }
  if (!any) return null;
  if (hi === lo) return { lo: lo - 1, hi: hi + 1 };
  return { lo, hi };
}

function yOf(value: number, range: { lo: number; hi: number }, height: number): number {
  return round(height - ((value - range.lo) / (range.hi - range.lo)) * height);
}

/**
 * SVG path (M/L commands) of the values over the window. x is time across
 * `width`; y is scaled to min..max of the values with 0 always in range. A
 * null value (or an unparseable timestamp) breaks the line: the next value
 * starts a new subpath with M. Null when there is no finite value.
 */
export function sparklinePath(
  points: readonly SparklinePoint[],
  window: SparklineWindow,
  width: number,
  height: number,
): string | null {
  const span = window.endMs - window.startMs;
  if (!(span > 0)) return null;
  const range = valueRange(points);
  if (!range) return null;
  const parts: string[] = [];
  let penDown = false;
  for (const p of points) {
    const t = Date.parse(p.ts);
    const v = p.value;
    if (v == null || !Number.isFinite(v) || !Number.isFinite(t)) {
      penDown = false;
      continue;
    }
    const x = round(((t - window.startMs) / span) * width);
    parts.push(`${penDown ? "L" : "M"}${x} ${yOf(v, range, height)}`);
    penDown = true;
  }
  return parts.length > 0 ? parts.join(" ") : null;
}

/** y of the zero line on the same scale as `sparklinePath`; null without a finite value. */
export function zeroY(points: readonly SparklinePoint[], height: number): number | null {
  const range = valueRange(points);
  return range ? yOf(0, range, height) : null;
}

/**
 * Horizontal extent of an episode span, clipped to the window, at least 1
 * wide. Null when it lies entirely outside the window or a bound does not parse.
 */
export function sparklineSpan(
  fromIso: string,
  toIso: string,
  window: SparklineWindow,
  width: number,
): { x: number; w: number } | null {
  const span = window.endMs - window.startMs;
  const a = Date.parse(fromIso);
  const b = Date.parse(toIso);
  if (!(span > 0) || !Number.isFinite(a) || !Number.isFinite(b)) return null;
  const from = Math.min(a, b);
  const to = Math.max(a, b);
  if (to < window.startMs || from > window.endMs) return null;
  const left = ((Math.max(from, window.startMs) - window.startMs) / span) * width;
  const right = ((Math.min(to, window.endMs) - window.startMs) / span) * width;
  const w = Math.max(1, right - left);
  const x = Math.min(left, width - w);
  return { x: round(Math.max(0, x)), w: round(w) };
}

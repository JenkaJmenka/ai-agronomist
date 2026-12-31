/**
 * Pure geometry for the panel's thumbnail of the main drift chart (ADR-117 D10). No DOM.
 *
 * Several columns share one time axis (`times`, epoch milliseconds) and one y range: min..max
 * of every finite value, not widened to zero. A null value breaks a line, as `sparkline.ts` does.
 */

export interface MiniWindow {
  readonly startMs: number;
  readonly endMs: number;
}

export interface MiniRange {
  readonly lo: number;
  readonly hi: number;
}

export type MiniColumn = readonly (number | null)[];

const round = (n: number): number => Math.round(n * 100) / 100;

const isFiniteValue = (v: number | null | undefined): v is number =>
  typeof v === "number" && Number.isFinite(v);

/**
 * min..max of the finite values of every column; a flat range is widened by 1 each side.
 * Null when no column holds a finite value.
 */
export function sharedRange(columns: readonly MiniColumn[]): MiniRange | null {
  let lo = Number.POSITIVE_INFINITY;
  let hi = Number.NEGATIVE_INFINITY;
  for (const column of columns) {
    for (const v of column) {
      if (!isFiniteValue(v)) continue;
      if (v < lo) lo = v;
      if (v > hi) hi = v;
    }
  }
  if (lo > hi) return null;
  if (lo === hi) return { lo: lo - 1, hi: hi + 1 };
  return { lo, hi };
}

/** y of a value on `range`, 0 at the top and `height` at the bottom. */
export function valueY(value: number, range: MiniRange, height: number): number {
  return round(height - ((value - range.lo) / (range.hi - range.lo)) * height);
}

function timeX(ms: number, window: MiniWindow, width: number): number | null {
  const span = window.endMs - window.startMs;
  if (!(span > 0) || !Number.isFinite(ms)) return null;
  return round(((ms - window.startMs) / span) * width);
}

function linePath(
  column: MiniColumn,
  times: readonly number[],
  window: MiniWindow,
  range: MiniRange,
  width: number,
  height: number,
): string | null {
  const parts: string[] = [];
  let penDown = false;
  column.forEach((v, i) => {
    const x = timeX(times[i] ?? Number.NaN, window, width);
    if (!isFiniteValue(v) || x === null) {
      penDown = false;
      return;
    }
    parts.push(`${penDown ? "L" : "M"}${x} ${valueY(v, range, height)}`);
    penDown = true;
  });
  return parts.length > 0 ? parts.join(" ") : null;
}

/**
 * One SVG path (M/L commands) per column, all on the shared range of every column. A column
 * without a finite value gives null; so does every column when the window is empty.
 */
export function linePaths(
  columns: readonly MiniColumn[],
  times: readonly number[],
  window: MiniWindow,
  width: number,
  height: number,
): (string | null)[] {
  const range = sharedRange(columns);
  if (!range || !(window.endMs > window.startMs)) return columns.map(() => null);
  return columns.map((column) => linePath(column, times, window, range, width, height));
}

/**
 * A closed path between `upper` and `lower`: one polygon per run of samples where both are
 * finite (forward along `upper`, back along `lower`). Null when no such sample exists.
 */
export function areaBetweenPath(
  upper: MiniColumn,
  lower: MiniColumn,
  times: readonly number[],
  window: MiniWindow,
  width: number,
  height: number,
  range: MiniRange,
): string | null {
  const runs: { x: number; top: number; bottom: number }[][] = [];
  let run: { x: number; top: number; bottom: number }[] = [];
  upper.forEach((u, i) => {
    const l = lower[i];
    const x = timeX(times[i] ?? Number.NaN, window, width);
    if (!isFiniteValue(u) || !isFiniteValue(l) || x === null) {
      if (run.length > 0) runs.push(run);
      run = [];
      return;
    }
    run.push({ x, top: valueY(u, range, height), bottom: valueY(l, range, height) });
  });
  if (run.length > 0) runs.push(run);
  if (runs.length === 0) return null;
  return runs
    .map((r) => {
      const forward = r.map((p, i) => `${i === 0 ? "M" : "L"}${p.x} ${p.top}`);
      const back = [...r].reverse().map((p) => `L${p.x} ${p.bottom}`);
      return `${[...forward, ...back].join(" ")} Z`;
    })
    .join(" ");
}

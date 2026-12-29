/**
 * Data for the Drift Watch chart page: main chart, drift-score strip, episode ribbons and
 * the year strip line (ADR-117 D4-D8). Pure functions: no React, no DOM, no clock.
 */

import type uPlot from "uplot";

import type {
  DriftSeries,
  DriftSeriesEpisode,
  DriftSeriesPoint,
} from "@/features/drift-watch/api/driftWatch";
import type { ChartWindow } from "@/features/drift-watch/lib/driftChartWindow";
import { DAY_MS, HOUR_MS } from "@/features/drift-watch/lib/driftChartWindow";
import { bandLabel, episodeKey } from "@/features/drift-watch/lib/driftSeries";

export type ChartMode = "paired" | "deviation";
export type ScoreDirection = "+" | "-" | null;

const finite = (value: number | null | undefined): number | null =>
  typeof value === "number" && Number.isFinite(value) ? value : null;

const toSec = (iso: string): number => Date.parse(iso) / 1000;

/**
 * "paired" for a paired_probes input with at least one point carrying both a finite target and
 * a finite reference, else "deviation" (ADR-117 D6). Never decided by a channel name.
 */
export function chartMode(series: Pick<DriftSeries, "kind" | "points">): ChartMode {
  if (series.kind !== "paired_probes") return "deviation";
  const hasPair = series.points.some(
    (p) => finite(p.target) !== null && finite(p.reference) !== null,
  );
  return hasPair ? "paired" : "deviation";
}

/**
 * Points with `fromMs <= ts <= toMs`; a point whose ts does not parse is dropped. `times`, when
 * given, holds `Date.parse(points[i].ts)` for each point, so a moving window does not parse again.
 */
export function pointsInWindow(
  points: readonly DriftSeriesPoint[],
  win: ChartWindow,
  times?: readonly number[],
): DriftSeriesPoint[] {
  return points.filter((p, i) => {
    const ms = times ? times[i] : Date.parse(p.ts);
    return Number.isFinite(ms) && ms >= win.fromMs && ms <= win.toMs;
  });
}

/**
 * Main chart columns, x in epoch seconds.
 * paired: [x, target, reference]; deviation: [x, dev, 0, +alertFloor, -alertFloor].
 */
export function mainChartData(
  points: readonly DriftSeriesPoint[],
  mode: ChartMode,
  alertFloor: number,
): uPlot.AlignedData {
  const x = points.map((p) => toSec(p.ts));
  if (mode === "paired") {
    return [x, points.map((p) => finite(p.target)), points.map((p) => finite(p.reference))];
  }
  return [
    x,
    points.map((p) => finite(p.dev)),
    points.map(() => 0),
    points.map(() => alertFloor),
    points.map(() => -alertFloor),
  ];
}

/**
 * The drift score per point: s_pos for "+", s_neg for "-", and without a direction the larger
 * finite one of the two (null when neither is finite).
 */
export function scoreValues(
  points: readonly DriftSeriesPoint[],
  direction: ScoreDirection,
): (number | null)[] {
  return points.map((p) => {
    const pos = finite(p.s_pos);
    const neg = finite(p.s_neg);
    if (direction === "+") return pos;
    if (direction === "-") return neg;
    if (pos === null) return neg;
    if (neg === null) return pos;
    return Math.max(pos, neg);
  });
}

export interface ScoreChartData {
  /** [x, score] plus [h, dots] when h is a finite number. */
  readonly data: uPlot.AlignedData;
  readonly hasScore: boolean;
  readonly hasThreshold: boolean;
}

/** Index of the point nearest in time to each detection inside the points' time range. */
function detectionIndexes(xsMs: readonly number[], detectionTimes: readonly string[]): Set<number> {
  const found = new Set<number>();
  const valid = xsMs.filter(Number.isFinite);
  if (valid.length === 0) return found;
  const lo = Math.min(...valid);
  const hi = Math.max(...valid);
  for (const iso of detectionTimes) {
    const at = Date.parse(iso);
    if (!Number.isFinite(at) || at < lo || at > hi) continue;
    let best = -1;
    let bestGap = Number.POSITIVE_INFINITY;
    xsMs.forEach((ms, i) => {
      const gap = Math.abs(ms - at);
      if (gap < bestGap) {
        best = i;
        bestGap = gap;
      }
    });
    if (best >= 0) found.add(best);
  }
  return found;
}

/**
 * Drift-score strip columns (ADR-117 D8). With a finite `h`, a constant threshold column and a
 * dots column that holds `h` at the point nearest each detection time, null elsewhere.
 */
export function scoreChartData(
  points: readonly DriftSeriesPoint[],
  direction: ScoreDirection,
  h: number | null | undefined,
  detectionTimes: readonly string[],
): ScoreChartData {
  const xsMs = points.map((p) => Date.parse(p.ts));
  const x = xsMs.map((ms) => ms / 1000);
  const score = scoreValues(points, direction);
  const hasScore = score.some((v) => v !== null);
  const threshold = finite(h);
  if (threshold === null) {
    return { data: [x, score], hasScore, hasThreshold: false };
  }
  const hits = detectionIndexes(xsMs, detectionTimes);
  const dots = points.map((_, i) => (hits.has(i) ? threshold : null));
  return {
    data: [x, score, points.map(() => threshold), dots],
    hasScore,
    hasThreshold: true,
  };
}

export interface EpisodeRibbon {
  readonly key: string;
  readonly label: ReturnType<typeof bandLabel>;
  readonly direction: string;
  readonly suppressed: boolean;
  /** The page's own episode. */
  readonly highlighted: boolean;
  readonly firstDetectedTs: string;
  /** Fractions of the window, 0..1. */
  readonly left: number;
  readonly width: number;
}

/** The colour token of each ribbon label, as `BAND_CLASSES` (lib/driftSeries.ts) colours them. */
export const RIBBON_LABEL_TOKEN: Record<EpisodeRibbon["label"], string> = {
  unlabelled: "var(--sev-warning)",
  confirmed_drift: "var(--sev-ok)",
  false_alarm: "var(--text-muted)",
};

const MIN_RIBBON_FRACTION = 0.004;

/** One ribbon per stored episode that overlaps the window, clipped to it (ADR-117 D7). */
export function episodeRibbons(
  inputId: string,
  episodes: readonly DriftSeriesEpisode[],
  win: ChartWindow,
  highlightKey: string | null,
): EpisodeRibbon[] {
  const span = win.toMs - win.fromMs;
  if (!(span > 0)) return [];
  const ribbons: EpisodeRibbon[] = [];
  for (const ep of episodes) {
    const a = Date.parse(ep.onset_ts ?? ep.first_detected_ts);
    const b = Date.parse(ep.last_confirmed_ts ?? ep.first_detected_ts);
    if (!Number.isFinite(a) || !Number.isFinite(b)) continue;
    const start = Math.min(a, b);
    const end = Math.max(a, b);
    if (end < win.fromMs || start > win.toMs) continue;
    const left = (Math.max(start, win.fromMs) - win.fromMs) / span;
    const right = (Math.min(end, win.toMs) - win.fromMs) / span;
    const key = episodeKey(inputId, ep.direction, ep.first_detected_ts);
    ribbons.push({
      key,
      label: bandLabel(ep.label),
      direction: ep.direction,
      suppressed: Boolean(ep.suppressed_by),
      highlighted: key === highlightKey,
      firstDetectedTs: ep.first_detected_ts,
      left,
      width: Math.max(MIN_RIBBON_FRACTION, right - left),
    });
  }
  return ribbons;
}

export interface DailyMean {
  /** That day's 12:00 UTC, ISO-8601. */
  readonly ts: string;
  readonly value: number;
}

/** Mean of the picked value per UTC day; days without a finite value are skipped. */
export function dailyMeans(
  points: readonly DriftSeriesPoint[],
  pick: (point: DriftSeriesPoint) => number | null | undefined,
): DailyMean[] {
  const sums = new Map<number, { sum: number; n: number }>();
  for (const p of points) {
    const ms = Date.parse(p.ts);
    const v = finite(pick(p));
    if (!Number.isFinite(ms) || v === null) continue;
    const day = Math.floor(ms / DAY_MS);
    const acc = sums.get(day) ?? { sum: 0, n: 0 };
    acc.sum += v;
    acc.n += 1;
    sums.set(day, acc);
  }
  return [...sums.entries()]
    .sort((a, b) => a[0] - b[0])
    .map(([day, { sum, n }]) => ({
      ts: new Date(day * DAY_MS + 12 * HOUR_MS).toISOString(),
      value: sum / n,
    }));
}

/** Least-squares non-decreasing fit (pool adjacent violators), equal weights. */
function isotonic(values: readonly number[]): number[] {
  const blocks: { mean: number; n: number }[] = [];
  for (const v of values) {
    blocks.push({ mean: v, n: 1 });
    while (blocks.length > 1) {
      const last = blocks[blocks.length - 1];
      const prev = blocks[blocks.length - 2];
      if (prev.mean <= last.mean) break;
      blocks.splice(blocks.length - 2, 2, {
        mean: (prev.mean * prev.n + last.mean * last.n) / (prev.n + last.n),
        n: prev.n + last.n,
      });
    }
  }
  return blocks.flatMap((b) => Array.from({ length: b.n }, () => b.mean));
}

/**
 * Label positions: the same number of values in the same order, moved as little as needed
 * (least squares) so that neighbours in sorted order are at least `minGap` apart and all lie
 * in lo..hi. When the bounds cannot hold the gaps, the labels are spread evenly over lo..hi.
 */
export function spreadLabels(
  ys: readonly number[],
  minGap: number,
  lo: number,
  hi: number,
): number[] {
  const n = ys.length;
  if (n === 0) return [];
  const order = ys.map((_, i) => i).sort((a, b) => ys[a] - ys[b] || a - b);
  const gap = Math.max(0, minGap);
  const top = hi - (n - 1) * gap;
  const placed: number[] = new Array<number>(n);
  if (top < lo) {
    order.forEach((idx, rank) => {
      placed[idx] = n === 1 ? lo : lo + (rank * (hi - lo)) / (n - 1);
    });
    return placed;
  }
  // Remove the gaps, fit a non-decreasing sequence, clamp to the shared bounds, add the gaps back.
  const shifted = order.map((idx, rank) => ys[idx] - rank * gap);
  const fitted = isotonic(shifted).map((z) => Math.min(top, Math.max(lo, z)));
  order.forEach((idx, rank) => {
    placed[idx] = fitted[rank] + rank * gap;
  });
  return placed;
}

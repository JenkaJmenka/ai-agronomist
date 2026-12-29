/**
 * Trailing 24 h mean of the paired lines (ADR-117 A2). Pure: no React, no DOM, no clock.
 *
 * A daily swing shared by target and reference fills a wide window with a dense band; the mean of
 * the trailing 24 h removes it exactly and ends on the same 24 h the "gap now" number averages.
 */

import type { DriftSeriesPoint } from "@/features/drift-watch/api/driftWatch";
import { HOUR_MS } from "@/features/drift-watch/lib/driftChartWindow";

/** Length of the trailing window each mean covers. */
export const MEAN_SPAN_MS = 24 * HOUR_MS;
/** A mean needs readings reaching back at least this far inside its window, else it is empty. */
export const MEAN_MIN_COVER_MS = 18 * HOUR_MS;

type MeanField = "target" | "reference";
const FIELDS: readonly MeanField[] = ["target", "reference"];

const finite = (v: number | null | undefined): v is number =>
  typeof v === "number" && Number.isFinite(v);

/** Running sum and the indices of the finite readings of one field inside the window. */
interface FieldWindow {
  sum: number;
  readonly idx: number[];
  head: number;
}

/**
 * A copy of `points` (same length and order) where `target` and `reference` of point i are the
 * mean of that field's finite values over the points j with
 * `times[i] - MEAN_SPAN_MS < times[j] <= times[i]`. A mean is null when there is no such value
 * or when the earliest of them is later than `times[i] - MEAN_MIN_COVER_MS`, so the first 18 h of
 * a series and of the data after a gap are empty. Every other field is copied unchanged.
 *
 * `times[i]` is `Date.parse(points[i].ts)`; a point whose time is not finite gets null for both
 * and is never part of a window. Points are in time order, as the series route returns them; one
 * pass with a sliding window.
 */
export function meanPoints(
  points: readonly DriftSeriesPoint[],
  times: readonly number[],
): DriftSeriesPoint[] {
  const windows: Record<MeanField, FieldWindow> = {
    target: { sum: 0, idx: [], head: 0 },
    reference: { sum: 0, idx: [], head: 0 },
  };
  let lo = 0;
  return points.map((point, i) => {
    const t = times[i];
    if (!finite(t)) return { ...point, target: null, reference: null };
    for (const field of FIELDS) {
      const v = point[field];
      if (finite(v)) {
        windows[field].sum += v;
        windows[field].idx.push(i);
      }
    }
    // Drop the points that left the window; a point without a time was never added.
    while (lo < i && !(finite(times[lo]) && times[lo] > t - MEAN_SPAN_MS)) {
      if (finite(times[lo])) {
        for (const field of FIELDS) {
          const w = windows[field];
          if (w.head < w.idx.length && w.idx[w.head] === lo) {
            w.sum -= points[lo][field] as number;
            w.head += 1;
          }
        }
      }
      lo += 1;
    }
    const meanOf = (field: MeanField): number | null => {
      const w = windows[field];
      const count = w.idx.length - w.head;
      if (count <= 0) return null;
      if (times[w.idx[w.head]] > t - MEAN_MIN_COVER_MS) return null;
      return w.sum / count;
    };
    return { ...point, target: meanOf("target"), reference: meanOf("reference") };
  });
}

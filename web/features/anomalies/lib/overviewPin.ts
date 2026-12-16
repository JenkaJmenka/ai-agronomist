/**
 * The pinned overview window (ADR-093 D1/D2/D4): after "Show this day" the
 * page window is one UTC day, while the Episodes overview keeps the period it
 * showed at the click. The period lives in the URL as `overviewFrom` /
 * `overviewTo`, kept as the exact strings the card received so the spans
 * query key does not change.
 */

import { DAY_MS } from "@/features/anomalies/lib/episodeOverview";

export interface OverviewPinParams {
  readonly from: Date | null;
  readonly to: Date | null;
  readonly overviewFrom: string | null;
  readonly overviewTo: string | null;
}

export interface OverviewPin {
  /** The pinned period start, byte for byte as in the URL. */
  readonly windowStart: string;
  /** The pinned period end, byte for byte as in the URL. */
  readonly windowEnd: string;
  /** The page day, `YYYY-MM-DD` (UTC). */
  readonly day: string;
}

/** The four URL values one "Show this day" writes in a single update. */
export interface ShowDayValues {
  readonly from: Date;
  readonly to: Date;
  readonly overviewFrom: string;
  readonly overviewTo: string;
}

/** The URL values "Show whole period" writes: the period, no pin params. */
export interface ShowPeriodValues {
  readonly from: Date;
  readonly to: Date;
  readonly overviewFrom: null;
  readonly overviewTo: null;
}

function parseMs(value: string): number | null {
  const ms = Date.parse(value);
  return Number.isNaN(ms) ? null : ms;
}

/**
 * ADR-093 D2: the pin is active iff all four params are present, the period
 * parses with `overviewFrom < overviewTo`, the page window is exactly one UTC
 * day, and that day overlaps the period. Otherwise `null`.
 */
export function activeOverviewPin(params: OverviewPinParams): OverviewPin | null {
  const { from, to, overviewFrom, overviewTo } = params;
  if (from === null || to === null || overviewFrom === null || overviewTo === null) return null;
  const startMs = parseMs(overviewFrom);
  const endMs = parseMs(overviewTo);
  if (startMs === null || endMs === null || startMs >= endMs) return null;
  const fromMs = from.getTime();
  const toMs = to.getTime();
  if (Number.isNaN(fromMs) || Number.isNaN(toMs)) return null;
  if (fromMs % DAY_MS !== 0) return null;
  if (toMs - fromMs !== DAY_MS) return null;
  if (!(fromMs <= endMs && toMs > startMs)) return null;
  return {
    windowStart: overviewFrom,
    windowEnd: overviewTo,
    day: from.toISOString().slice(0, 10),
  };
}

/**
 * ADR-093 D1: the page goes to `[day, day + 1)`; the period is the active
 * pin's (a second "Show this day" keeps the first period) or else the window
 * the card shows now.
 */
export function showDayValues(
  day: string,
  currentWindowStart: string,
  currentWindowEnd: string,
  pin: OverviewPin | null,
): ShowDayValues {
  const from = new Date(`${day}T00:00:00.000Z`);
  return {
    from,
    to: new Date(from.getTime() + DAY_MS),
    overviewFrom: pin?.windowStart ?? currentWindowStart,
    overviewTo: pin?.windowEnd ?? currentWindowEnd,
  };
}

/** ADR-093 D4: the page goes back to the pinned period and the pin is removed. */
export function showPeriodValues(pin: OverviewPin): ShowPeriodValues {
  return {
    from: new Date(pin.windowStart),
    to: new Date(pin.windowEnd),
    overviewFrom: null,
    overviewTo: null,
  };
}

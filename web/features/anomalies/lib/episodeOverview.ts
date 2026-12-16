/**
 * Pure bucketing rules of the episode overview (ADR-077 D4): the review-status
 * bar and the per-day, calendar and detector × week views.
 *
 * Everything is in UTC, the zone every timestamp on the page is shown in.
 * Only episodes, detectors and verdicts are read: no detector id or channel
 * name is listed here, so a new detector needs no change in this file.
 */

import type { EpisodeSpan } from "@/features/anomalies/api/episodeSpans";

export const DAY_MS = 86_400_000;
const HOUR_MS = 3_600_000;
const PALETTE_SIZE = 8;

/** The fields of a span the rules read. */
export type OverviewSpan = Pick<EpisodeSpan, "detector" | "start_ts" | "end_ts" | "verdict">;

export interface DayEpisodeCount {
  /** UTC day, `YYYY-MM-DD`. */
  readonly day: string;
  readonly total: number;
  /** Episodes started that day, per detector (only detectors with ≥ 1). */
  readonly byDetector: Readonly<Record<string, number>>;
}

export interface DayHours {
  readonly day: string;
  /** Hours of all spans inside this UTC day and inside the window. */
  readonly hours: number;
  /** Spans that overlap this UTC day. */
  readonly episodes: number;
}

export interface DetectorWeekRow {
  readonly detector: string;
  readonly total: number;
  /** One count per entry of `weeks`, same order. */
  readonly counts: readonly number[];
}

export interface DetectorWeekMatrix {
  /** Monday of each week of the window, `YYYY-MM-DD`, ascending. */
  readonly weeks: readonly string[];
  /** Sorted by total descending, then detector name. */
  readonly rows: readonly DetectorWeekRow[];
}

export interface VerdictCounts {
  readonly real: number;
  readonly false: number;
  readonly unclear: number;
  readonly notReviewed: number;
}

function toMs(iso: string): number {
  return Date.parse(iso);
}

/** `YYYY-MM-DD` of the UTC day holding `ms`. */
function dayKeyOfMs(ms: number): string {
  return new Date(ms).toISOString().slice(0, 10);
}

/** Midnight UTC of the day holding `ms`. */
function dayStartMs(ms: number): number {
  return Math.floor(ms / DAY_MS) * DAY_MS;
}

function byName(a: string, b: string): number {
  if (a < b) return -1;
  if (a > b) return 1;
  return 0;
}

/** Parsed, valid bounds of a span; null when a timestamp does not parse. */
function spanBounds(span: OverviewSpan): { start: number; end: number } | null {
  const start = toMs(span.start_ts);
  const end = toMs(span.end_ts);
  if (!Number.isFinite(start) || !Number.isFinite(end)) return null;
  return { start, end: Math.max(start, end) };
}

/**
 * True when `[start, end]` touches `[from, to)`. A zero-length span belongs to
 * the interval holding its instant; a span ending exactly at `from` does not.
 */
function overlaps(start: number, end: number, from: number, to: number): boolean {
  if (start === end) return start >= from && start < to;
  return start < to && end > from;
}

/** Every UTC day from the day of `windowStart` to the day of `windowEnd`, inclusive. */
export function utcDaysOfWindow(windowStart: string, windowEnd: string): string[] {
  const from = toMs(windowStart);
  const to = toMs(windowEnd);
  if (!Number.isFinite(from) || !Number.isFinite(to) || to < from) return [];
  const days: string[] = [];
  for (let ms = dayStartMs(from); ms <= to; ms += DAY_MS) {
    days.push(dayKeyOfMs(ms));
  }
  return days;
}

/**
 * Index of the day a start instant falls on, clamped to the given days so a
 * span that started before the first day counts on the first (and one after
 * the last on the last): the sum over days stays the number of spans.
 */
function clampedIndex(key: string, keys: readonly string[]): number {
  const first = keys[0];
  const last = keys[keys.length - 1];
  if (first === undefined || last === undefined) return -1;
  if (key <= first) return 0;
  if (key >= last) return keys.length - 1;
  return keys.indexOf(key);
}

/** View A: each span counts once, on the UTC day of its `start_ts`, per detector. */
export function episodesPerDay(
  spans: readonly OverviewSpan[],
  days: readonly string[],
): DayEpisodeCount[] {
  const totals = days.map(() => 0);
  const perDetector = days.map((): Record<string, number> => ({}));
  for (const span of spans) {
    const bounds = spanBounds(span);
    if (bounds === null) continue;
    const index = clampedIndex(dayKeyOfMs(bounds.start), days);
    const bucket = perDetector[index];
    if (index < 0 || bucket === undefined) continue;
    totals[index] = (totals[index] ?? 0) + 1;
    bucket[span.detector] = (bucket[span.detector] ?? 0) + 1;
  }
  return days.map((day, i) => ({ day, total: totals[i] ?? 0, byDetector: perDetector[i] ?? {} }));
}

/**
 * View B: for each UTC day, the hours of every span inside that day and inside
 * the window, and the number of spans overlapping the day.
 */
export function hoursPerDay(
  spans: readonly OverviewSpan[],
  days: readonly string[],
  windowStart: string,
  windowEnd: string,
): DayHours[] {
  const winFrom = toMs(windowStart);
  const winTo = toMs(windowEnd);
  const bounds = spans
    .map(spanBounds)
    .filter((b): b is { start: number; end: number } => b !== null);
  return days.map((day) => {
    const dayFrom = toMs(`${day}T00:00:00Z`);
    const dayTo = dayFrom + DAY_MS;
    let ms = 0;
    let episodes = 0;
    for (const { start, end } of bounds) {
      if (!overlaps(start, end, dayFrom, dayTo)) continue;
      episodes += 1;
      const from = Math.max(start, dayFrom, winFrom);
      const to = Math.min(end, dayTo, winTo);
      if (to > from) ms += to - from;
    }
    return { day, hours: ms / HOUR_MS, episodes };
  });
}

/**
 * Shade 0..4 of a cell. 0 only when `value` is 0 and the cell has no episode;
 * otherwise `ceil(4 × value / max)` clamped to 1..4, so a cell with episodes
 * and 0 hours still gets level 1. `episodeCount` defaults to `value` (the count
 * views); the hours view passes its episode count.
 */
export function shadeLevel(value: number, max: number, episodeCount: number = value): number {
  const hasEpisodes = episodeCount > 0 || value > 0;
  if (!hasEpisodes) return 0;
  if (!(max > 0) || !(value > 0)) return 1;
  return Math.min(4, Math.max(1, Math.ceil((4 * value) / max)));
}

/** Monday 00:00 UTC of the ISO week holding `iso`, as `YYYY-MM-DD`. */
export function isoWeekStart(iso: string): string {
  const dayStart = dayStartMs(toMs(iso));
  const weekday = new Date(dayStart).getUTCDay(); // 0 = Sunday
  const sinceMonday = (weekday + 6) % 7;
  return dayKeyOfMs(dayStart - sinceMonday * DAY_MS);
}

/** View D: counts per detector and ISO week of `start_ts`. */
export function detectorWeekMatrix(
  spans: readonly OverviewSpan[],
  windowStart: string,
  windowEnd: string,
): DetectorWeekMatrix {
  const from = toMs(windowStart);
  const to = toMs(windowEnd);
  if (!Number.isFinite(from) || !Number.isFinite(to) || to < from) return { weeks: [], rows: [] };
  const weeks: string[] = [];
  const lastWeek = toMs(`${isoWeekStart(windowEnd)}T00:00:00Z`);
  for (let ms = toMs(`${isoWeekStart(windowStart)}T00:00:00Z`); ms <= lastWeek; ms += 7 * DAY_MS) {
    weeks.push(dayKeyOfMs(ms));
  }
  const counts = new Map<string, number[]>();
  for (const span of spans) {
    const bounds = spanBounds(span);
    if (bounds === null) continue;
    const index = clampedIndex(isoWeekStart(span.start_ts), weeks);
    if (index < 0) continue;
    const row = counts.get(span.detector) ?? weeks.map(() => 0);
    row[index] = (row[index] ?? 0) + 1;
    counts.set(span.detector, row);
  }
  const rows = [...counts.entries()].map(([detector, row]) => ({
    detector,
    total: row.reduce((sum, n) => sum + n, 0),
    counts: row,
  }));
  rows.sort((a, b) => b.total - a.total || byName(a.detector, b.detector));
  return { weeks, rows };
}

/** Bar C: spans per Operator Feedback verdict; the four add up to `spans.length`. */
export function verdictCounts(spans: readonly OverviewSpan[]): VerdictCounts {
  let real = 0;
  let falseCount = 0;
  let unclear = 0;
  let notReviewed = 0;
  for (const span of spans) {
    if (span.verdict === "confirmed_anomaly") real += 1;
    else if (span.verdict === "false_positive") falseCount += 1;
    else if (span.verdict === "unclear") unclear += 1;
    else notReviewed += 1;
  }
  return { real, false: falseCount, unclear, notReviewed };
}

/** Spans overlapping the UTC day `day` (`YYYY-MM-DD`), sorted by `start_ts`. */
export function spansOfDay<T extends OverviewSpan>(spans: readonly T[], day: string): T[] {
  const dayFrom = toMs(`${day}T00:00:00Z`);
  const dayTo = dayFrom + DAY_MS;
  return spans
    .map((span) => ({ span, bounds: spanBounds(span) }))
    .filter(
      (entry): entry is { span: T; bounds: { start: number; end: number } } =>
        entry.bounds !== null && overlaps(entry.bounds.start, entry.bounds.end, dayFrom, dayTo),
    )
    .sort((a, b) => a.bounds.start - b.bounds.start)
    .map((entry) => entry.span);
}

/** Display name of a detector id: underscores shown as spaces. */
export function detectorLabel(id: string): string {
  return id.replaceAll("_", " ");
}

/**
 * Colour per detector: the distinct names sorted, the n-th (0-based) gets
 * `var(--chart-${(n % 8) + 1})`. Independent of the order of appearance.
 */
export function detectorColorVars(detectors: Iterable<string>): Record<string, string> {
  const names = [...new Set(detectors)].sort(byName);
  const colours: Record<string, string> = {};
  names.forEach((name, n) => {
    colours[name] = `var(--chart-${(n % PALETTE_SIZE) + 1})`;
  });
  return colours;
}

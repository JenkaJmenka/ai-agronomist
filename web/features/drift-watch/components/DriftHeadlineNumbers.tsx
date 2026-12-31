import type { ChartMode } from "@/features/drift-watch/lib/driftChartData";
import { DASH, formatDate, formatTs } from "@/features/drift-watch/lib/driftFormat";
import {
  formatDayCount,
  formatSignedAdaptive,
  formatSignedValue,
  type GapNow,
  gapAfterWindow,
  gapOpposesEpisode,
} from "@/features/drift-watch/lib/driftHeadline";

/** The page's episode as the headline needs it: its arrow and the day it was first detected. */
export interface HeadlineEpisode {
  readonly direction: string;
  readonly first_detected_ts: string;
}

interface DriftHeadlineNumbersProps {
  readonly mode: ChartMode;
  readonly unit: string;
  readonly gap: GapNow;
  readonly days: number | null;
  readonly speedPerDay: number | null;
  /** True while the series the speed is fitted on has not arrived (ADR-117 L2). */
  readonly speedPending?: boolean;
  /** True while the episode is open; also true without an episode (days then show a dash). */
  readonly ongoing: boolean;
  /** The page's episode; null in input mode. */
  readonly episode?: HeadlineEpisode | null;
  /** End of the shown chart window (epoch ms); given, a later end of data is said (ADR-118 D4). */
  readonly windowEndMs?: number | null;
}

/** "gap at end of data, 27/12/26 (target vs reference)" (ADR-117 H1). */
function gapCaption(mode: ChartMode, endMs: number | null): string {
  const word = mode === "paired" ? "gap" : "deviation";
  const tail = mode === "paired" ? "(target vs reference)" : "(from normal)";
  const date = endMs === null ? "" : `, ${formatDate(endMs)}`;
  return `${word} at end of data${date} ${tail}`;
}

/** The muted line under a gap whose printed sign is against the episode's arrow (ADR-117 H2). */
function oppositeText(mode: ChartMode, episode: HeadlineEpisode): string {
  const arrow = episode.direction === "-" ? "down" : "up";
  const word = mode === "paired" ? "gap" : "deviation";
  return `opposite to the episode (${arrow}): ${word} has reversed since ${formatDate(episode.first_detected_ts)}`;
}

/** The three numbers of layout K (ADR-117 D9, H1-H3): gap at end of data, days, speed of drift. */
export function DriftHeadlineNumbers({
  mode,
  unit,
  gap,
  days,
  speedPerDay,
  speedPending = false,
  ongoing,
  episode = null,
  windowEndMs,
}: DriftHeadlineNumbersProps) {
  const u = unit.trim();
  const opposite =
    episode && gapOpposesEpisode(gap.value, episode.direction) ? oppositeText(mode, episode) : null;
  const later =
    gap.value !== null && gapAfterWindow(gap.endMs, windowEndMs) && typeof windowEndMs === "number"
      ? `later than the chart below, which ends ${formatTs(windowEndMs)}`
      : null;
  const figures = [
    {
      testId: "headline-gap",
      value: formatSignedValue(gap.value, unit),
      caption: gapCaption(mode, gap.endMs),
      captionTestId: "headline-gap-caption",
      note: opposite,
      later,
      critical: gap.critical && gap.value !== null,
      pending: false,
    },
    {
      testId: "headline-days",
      value: formatDayCount(days),
      caption: ongoing ? "since drift started" : "drift lasted",
      captionTestId: undefined,
      note: null,
      later: null,
      critical: false,
      pending: false,
    },
    {
      testId: "headline-speed",
      value: speedPending ? DASH : formatSignedAdaptive(speedPerDay, u ? `${u}/day` : "per day"),
      caption: "speed of drift",
      captionTestId: undefined,
      note: null,
      later: null,
      critical: false,
      pending: speedPending,
    },
  ];
  return (
    <div data-testid="headline-numbers" className="flex flex-wrap gap-10">
      {figures.map((f) => (
        <div key={f.testId} className="flex flex-col">
          <span
            data-testid={f.testId}
            data-critical={String(f.critical)}
            data-pending={f.testId === "headline-speed" ? String(f.pending) : undefined}
            className={`text-2xl font-semibold tabular-nums ${f.critical ? "text-sev-critical" : "text-text"}`}
          >
            {f.value}
          </span>
          <span data-testid={f.captionTestId} className="text-xs text-text-muted">
            {f.caption}
          </span>
          {f.note ? (
            <span data-testid="headline-gap-opposite" className="text-xs text-text-muted">
              {f.note}
            </span>
          ) : null}
          {f.later ? (
            <span data-testid="headline-gap-later" className="text-xs text-text-muted">
              {f.later}
            </span>
          ) : null}
        </div>
      ))}
    </div>
  );
}

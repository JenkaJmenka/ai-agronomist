"use client";

import { type ReactNode, useMemo, useState } from "react";

import { Card } from "@/components/ui/Card";
import { Skeleton } from "@/components/ui/Skeleton";
import type { EpisodeSpan } from "@/features/anomalies/api/episodeSpans";
import { DetectorWeekMatrix } from "@/features/anomalies/components/DetectorWeekMatrix";
import { EpisodeCalendarHeatmap } from "@/features/anomalies/components/EpisodeCalendarHeatmap";
import { EpisodesPerDayChart } from "@/features/anomalies/components/EpisodesPerDayChart";
import { ReviewStatusBar } from "@/features/anomalies/components/ReviewStatusBar";
import { useEpisodeSpans } from "@/features/anomalies/hooks/useEpisodeSpans";
import { useOverviewPin } from "@/features/anomalies/hooks/useOverviewPin";
import {
  detectorLabel,
  detectorWeekMatrix,
  episodesPerDay,
  hoursPerDay,
  spansOfDay,
  utcDaysOfWindow,
  verdictCounts,
} from "@/features/anomalies/lib/episodeOverview";
import { formatTime } from "@/lib/formatTime";

interface EpisodeOverviewCardProps {
  readonly windowStart: string | null;
  readonly windowEnd: string | null;
  readonly threshold: number;
  readonly enabled: boolean;
}

type OverviewView = "per-day" | "calendar" | "detector-week";

const VIEW_LABELS: Readonly<Record<OverviewView, string>> = {
  "per-day": "Per day",
  calendar: "Calendar",
  "detector-week": "Detector x week",
};

const VIEWS = ["per-day", "calendar", "detector-week"] as const;

function verdictLabel(verdict: EpisodeSpan["verdict"]): string {
  if (verdict === "confirmed_anomaly") return "Real";
  if (verdict === "false_positive") return "False";
  if (verdict === "unclear") return "Unclear";
  return "Not reviewed";
}

/**
 * Episode overview of the window (ADR-077 D4/D5/D7): the review-status bar,
 * the per-day / calendar / detector × week toggle, and the list of the
 * selected day with "Show this day". Errors stay inside the card.
 */
export function EpisodeOverviewCard({
  windowStart: propsStart,
  windowEnd: propsEnd,
  threshold,
  enabled,
}: EpisodeOverviewCardProps) {
  // While pinned (ADR-093 D2) the card keeps the period, not the page day.
  const { pin, showDay, showPeriod } = useOverviewPin();
  const windowStart = pin?.windowStart ?? propsStart;
  const windowEnd = pin?.windowEnd ?? propsEnd;
  const state = useEpisodeSpans({ windowStart, windowEnd, threshold, enabled });
  const { spans } = state;
  const [view, setView] = useState<OverviewView>("per-day");

  // A local selection belongs to one window + threshold + page day; a key
  // change drops it for good (reset during render, so a later return to the
  // same key cannot revive it). Without one, the pinned page day is selected.
  const selectionKey = `${windowStart ?? ""}|${windowEnd ?? ""}|${threshold}|${pin?.day ?? ""}`;
  const [selection, setSelection] = useState<{ key: string; day: string | null } | null>(null);
  if (selection !== null && selection.key !== selectionKey) setSelection(null);
  const selectedDay = selection?.key === selectionKey ? selection.day : (pin?.day ?? null);
  const onSelectDay = (day: string) => setSelection({ key: selectionKey, day });
  const onClearDay = () => setSelection({ key: selectionKey, day: null });

  const days = useMemo(
    () =>
      windowStart !== null && windowEnd !== null ? utcDaysOfWindow(windowStart, windowEnd) : [],
    [windowStart, windowEnd],
  );
  const counts = useMemo(() => verdictCounts(spans), [spans]);
  const perDay = useMemo(() => episodesPerDay(spans, days), [spans, days]);
  const calendar = useMemo(
    () =>
      windowStart !== null && windowEnd !== null
        ? hoursPerDay(spans, days, windowStart, windowEnd)
        : [],
    [spans, days, windowStart, windowEnd],
  );
  const matrix = useMemo(
    () =>
      windowStart !== null && windowEnd !== null
        ? detectorWeekMatrix(spans, windowStart, windowEnd)
        : { weeks: [], rows: [] },
    [spans, windowStart, windowEnd],
  );
  const daySpans = useMemo(
    () => (selectedDay !== null ? spansOfDay(spans, selectedDay) : []),
    [spans, selectedDay],
  );

  const isLoading = state.isLoading || (!enabled && spans.length === 0 && !state.isError);

  let body: ReactNode;
  if (state.isError) {
    body = (
      <p data-testid="episode-overview-error" role="alert" className="text-sm text-text-muted">
        Could not load the episode overview.
      </p>
    );
  } else if (isLoading) {
    body = (
      <div data-testid="episode-overview-loading" className="space-y-3">
        <Skeleton className="h-3 w-full" />
        <Skeleton className="h-40 w-full" />
      </div>
    );
  } else if (spans.length === 0) {
    body = (
      <div className="space-y-3">
        <ReviewStatusBar counts={counts} />
        <p data-testid="episode-overview-empty" className="text-sm text-text-muted">
          No episodes in this window.
        </p>
      </div>
    );
  } else {
    const showDayList = selectedDay !== null && view !== "detector-week";
    body = (
      <div className="space-y-4">
        <ReviewStatusBar counts={counts} />
        {state.truncated ? (
          <p data-testid="episode-overview-truncated" className="text-xs text-text-muted">
            Counts cover only part of the period. Narrow it to see them all.
          </p>
        ) : null}
        <div className="flex gap-1" role="tablist" aria-label="Episode view">
          {VIEWS.map((mode) => (
            <button
              key={mode}
              type="button"
              role="tab"
              aria-selected={view === mode}
              data-testid={`episode-view-tab-${mode}`}
              onClick={() => setView(mode)}
              className={`rounded-[var(--radius-control)] border px-3 py-1.5 text-sm ${
                view === mode
                  ? "border-accent font-medium text-accent"
                  : "border-border text-text-muted hover:text-text"
              }`}
            >
              {VIEW_LABELS[mode]}
            </button>
          ))}
        </div>
        <div role="tabpanel" aria-label={VIEW_LABELS[view]}>
          {view === "per-day" ? (
            <EpisodesPerDayChart
              days={perDay}
              selectedDay={selectedDay}
              onSelectDay={onSelectDay}
            />
          ) : view === "calendar" ? (
            <EpisodeCalendarHeatmap
              days={calendar}
              selectedDay={selectedDay}
              onSelectDay={onSelectDay}
            />
          ) : (
            <DetectorWeekMatrix matrix={matrix} />
          )}
        </div>
        {showDayList ? (
          <div data-testid="episode-day-list" className="space-y-2 border-t border-border pt-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-medium tabular-nums">
                {selectedDay} · {daySpans.length} episodes (UTC)
              </h3>
              <div className="flex gap-2">
                <button
                  type="button"
                  data-testid="episode-show-day"
                  onClick={() => {
                    if (windowStart !== null && windowEnd !== null) {
                      showDay(selectedDay, windowStart, windowEnd);
                    }
                  }}
                  className="rounded-[var(--radius-control)] border border-accent px-3 py-1 text-sm font-medium text-accent"
                >
                  Show this day
                </button>
                {pin !== null ? (
                  <button
                    type="button"
                    data-testid="episode-show-period"
                    onClick={showPeriod}
                    className="rounded-[var(--radius-control)] border border-border px-3 py-1 text-sm text-text-muted hover:text-text"
                  >
                    Show whole period
                  </button>
                ) : (
                  <button
                    type="button"
                    data-testid="episode-clear-day"
                    onClick={onClearDay}
                    className="rounded-[var(--radius-control)] border border-border px-3 py-1 text-sm text-text-muted hover:text-text"
                  >
                    Clear
                  </button>
                )}
              </div>
            </div>
            <ul className="space-y-1 text-sm">
              {daySpans.map((span) => (
                <li
                  key={span.episode_id}
                  data-testid="episode-day-item"
                  className="flex flex-wrap gap-x-3 tabular-nums"
                >
                  <span className="font-medium">{detectorLabel(span.detector)}</span>
                  <span className="text-text-muted">{span.channel}</span>
                  <span>
                    {formatTime(span.start_ts)}–{formatTime(span.end_ts)}
                  </span>
                  <span className="text-text-muted">{verdictLabel(span.verdict)}</span>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </div>
    );
  }

  return <Card title="Episodes overview">{body}</Card>;
}

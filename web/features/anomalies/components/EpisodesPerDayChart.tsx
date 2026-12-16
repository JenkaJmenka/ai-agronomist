"use client";

import {
  type DayEpisodeCount,
  detectorColorVars,
  detectorLabel,
} from "@/features/anomalies/lib/episodeOverview";

interface EpisodesPerDayChartProps {
  /** One entry per day of the window, empty days included (`episodesPerDay`). */
  readonly days: readonly DayEpisodeCount[];
  /** Selected UTC day, `YYYY-MM-DD`, or null. */
  readonly selectedDay: string | null;
  readonly onSelectDay: (day: string) => void;
}

/** At most this many x labels, so they never overlap on long windows. */
const MAX_X_LABELS = 8;

function labelStep(dayCount: number): number {
  return Math.max(1, Math.ceil(dayCount / MAX_X_LABELS));
}

/** View A (ADR-077 D4/D5): episodes per UTC day, stacked by detector. */
export function EpisodesPerDayChart({ days, selectedDay, onSelectDay }: EpisodesPerDayChartProps) {
  const colours = detectorColorVars(days.flatMap((d) => Object.keys(d.byDetector)));
  // `detectorColorVars` keys are the distinct detectors sorted by name: the
  // stacking and legend order, independent of the order of appearance.
  const detectors = Object.keys(colours);
  const max = days.reduce((m, d) => Math.max(m, d.total), 0);
  const step = labelStep(days.length);

  return (
    <div data-testid="episodes-per-day-chart" className="flex flex-col gap-2">
      <div className="flex gap-2">
        <div
          aria-hidden="true"
          className="flex h-40 flex-col justify-between text-right text-xs text-text-muted tabular-nums"
        >
          <span data-testid="episodes-per-day-max">{max}</span>
          <span>0</span>
        </div>
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <div
            data-testid="episodes-per-day-columns"
            className="flex h-40 items-end gap-px border-b border-l border-border"
          >
            {days.map((d) => {
              const selected = d.day === selectedDay;
              return (
                <button
                  key={d.day}
                  type="button"
                  data-testid={`episodes-day-${d.day}`}
                  aria-label={`${d.day}: ${d.total} episodes`}
                  aria-pressed={selected}
                  onClick={() => onSelectDay(d.day)}
                  className={`flex h-full min-w-0 flex-1 flex-col-reverse rounded-t-sm hover:bg-accent-soft focus-visible:outline-2 focus-visible:outline-focus-ring ${
                    selected ? "bg-accent-soft outline-2 outline-accent" : ""
                  }`}
                >
                  {max > 0 &&
                    detectors
                      .filter((det) => (d.byDetector[det] ?? 0) > 0)
                      .map((det) => {
                        const count = d.byDetector[det] ?? 0;
                        return (
                          <span
                            key={det}
                            data-testid="episodes-day-segment"
                            data-detector={det}
                            title={`${detectorLabel(det)}: ${count}`}
                            className="block w-full shrink-0"
                            style={{
                              height: `${(100 * count) / max}%`,
                              background: colours[det],
                            }}
                          />
                        );
                      })}
                </button>
              );
            })}
          </div>
          <div aria-hidden="true" className="flex gap-px text-xs text-text-muted tabular-nums">
            {days.map((d, i) => (
              <span
                key={d.day}
                data-testid={i % step === 0 ? "episodes-per-day-x-label" : undefined}
                className="min-w-0 flex-1 overflow-visible whitespace-nowrap"
              >
                {i % step === 0 ? d.day.slice(5) : ""}
              </span>
            ))}
          </div>
        </div>
      </div>
      {detectors.length > 0 ? (
        <ul
          data-testid="episodes-per-day-legend"
          className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-text-muted"
        >
          {detectors.map((det) => (
            <li
              key={det}
              data-testid="episodes-per-day-legend-item"
              className="flex items-center gap-1.5"
            >
              <span
                aria-hidden="true"
                className="inline-block size-2.5 rounded-sm"
                style={{ background: colours[det] }}
              />
              {detectorLabel(det)}
            </li>
          ))}
        </ul>
      ) : (
        <p data-testid="episodes-per-day-empty" className="text-xs text-text-muted">
          No episodes in this window
        </p>
      )}
    </div>
  );
}

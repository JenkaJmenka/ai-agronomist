"use client";

import { type DayHours, shadeLevel } from "@/features/anomalies/lib/episodeOverview";

interface EpisodeCalendarHeatmapProps {
  /** One entry per day of the window, ascending (`hoursPerDay`). */
  readonly days: readonly DayHours[];
  /** Selected UTC day, `YYYY-MM-DD`, or null. */
  readonly selectedDay: string | null;
  readonly onSelectDay: (day: string) => void;
}

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"] as const;
/** Row labels shown; the others stay blank so the column stays narrow. */
const LABELLED_ROWS = new Set([0, 2, 4]);
/** Accent share of the fill per shade level 1..4 (level 0 has no fill). */
const LEVEL_PERCENT = [0, 25, 45, 70, 95] as const;

/** Fill of a shade level: accent mixed into transparent; level 0 is border only. */
function shadeStyle(level: number): { background: string; borderColor: string } {
  if (level <= 0) return { background: "transparent", borderColor: "var(--border)" };
  const percent = LEVEL_PERCENT[Math.min(4, level)];
  return {
    background: `color-mix(in srgb, var(--accent) ${percent}%, transparent)`,
    borderColor: "transparent",
  };
}

/** 0 = Monday … 6 = Sunday, for a `YYYY-MM-DD` UTC day. */
function weekdayRow(day: string): number {
  return (new Date(`${day}T00:00:00Z`).getUTCDay() + 6) % 7;
}

function formatHours(hours: number): string {
  return `${Number(hours.toFixed(1))} h`;
}

/** Days laid out as 7 rows (Monday..Sunday) × one column per week. */
function layoutGrid(days: readonly DayHours[]): (DayHours | null)[][] {
  const first = days[0];
  if (first === undefined) return WEEKDAYS.map(() => []);
  const offset = weekdayRow(first.day);
  const weeks = Math.ceil((offset + days.length) / 7);
  const rows: (DayHours | null)[][] = WEEKDAYS.map(() => Array.from({ length: weeks }, () => null));
  days.forEach((d, i) => {
    const position = offset + i;
    const row = rows[position % 7];
    if (row) row[Math.floor(position / 7)] = d;
  });
  return rows;
}

/** View B (ADR-076 D4/D5): GitHub-style calendar of episode hours per UTC day. */
export function EpisodeCalendarHeatmap({
  days,
  selectedDay,
  onSelectDay,
}: EpisodeCalendarHeatmapProps) {
  const maxHours = days.reduce((m, d) => Math.max(m, d.hours), 0);
  const rows = layoutGrid(days);

  return (
    <div data-testid="episode-calendar-heatmap" className="flex flex-col gap-2">
      <div className="flex flex-col gap-0.5 overflow-x-auto">
        {rows.map((cells, r) => (
          <div
            key={WEEKDAYS[r]}
            data-testid={`heatmap-row-${r}`}
            data-weekday={WEEKDAYS[r]}
            className="flex items-center gap-0.5"
          >
            <span aria-hidden="true" className="w-8 shrink-0 text-xs text-text-muted">
              {LABELLED_ROWS.has(r) ? WEEKDAYS[r] : ""}
            </span>
            {cells.map((d, w) => {
              if (d === null) {
                // biome-ignore lint/suspicious/noArrayIndexKey: padding cells are positional
                return <span key={`pad-${w}`} aria-hidden="true" className="size-3.5 shrink-0" />;
              }
              const level = shadeLevel(d.hours, maxHours, d.episodes);
              const selected = d.day === selectedDay;
              return (
                <button
                  key={d.day}
                  type="button"
                  data-testid={`heatmap-day-${d.day}`}
                  data-level={level}
                  aria-label={`${d.day}: ${d.episodes} episodes, ${formatHours(d.hours)}`}
                  aria-pressed={selected}
                  title={`${d.day}: ${d.episodes} episodes, ${formatHours(d.hours)}`}
                  onClick={() => onSelectDay(d.day)}
                  className={`size-3.5 shrink-0 rounded-sm border focus-visible:outline-2 focus-visible:outline-focus-ring ${
                    selected ? "outline-2 outline-offset-1 outline-text" : ""
                  }`}
                  style={shadeStyle(level)}
                />
              );
            })}
          </div>
        ))}
      </div>
      <div
        data-testid="heatmap-legend"
        className="flex items-center gap-1 text-xs text-text-muted tabular-nums"
      >
        <span>less</span>
        {[0, 1, 2, 3, 4].map((level) => (
          <span
            key={level}
            aria-hidden="true"
            className="inline-block size-3 rounded-sm border"
            style={shadeStyle(level)}
          />
        ))}
        <span>more</span>
        <span data-testid="heatmap-legend-max" className="ml-2">
          max {formatHours(maxHours)}
        </span>
      </div>
    </div>
  );
}

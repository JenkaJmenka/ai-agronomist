import type { ChartMode } from "@/features/drift-watch/lib/driftChartData";
import {
  formatDayCount,
  formatSignedAdaptive,
  formatSignedValue,
  type GapNow,
} from "@/features/drift-watch/lib/driftHeadline";

interface DriftHeadlineNumbersProps {
  readonly mode: ChartMode;
  readonly unit: string;
  readonly gap: GapNow;
  readonly days: number | null;
  readonly speedPerDay: number | null;
  /** True while the episode is open; also true without an episode (days then show a dash). */
  readonly ongoing: boolean;
}

/** The three numbers of layout K (ADR-117 D9): gap now, days of drift, speed of drift. */
export function DriftHeadlineNumbers({
  mode,
  unit,
  gap,
  days,
  speedPerDay,
  ongoing,
}: DriftHeadlineNumbersProps) {
  const u = unit.trim();
  const figures = [
    {
      testId: "headline-gap",
      value: formatSignedValue(gap.value, unit),
      caption: mode === "paired" ? "gap now (target vs reference)" : "deviation now (from normal)",
      critical: gap.critical && gap.value !== null,
    },
    {
      testId: "headline-days",
      value: formatDayCount(days),
      caption: ongoing ? "since drift started" : "drift lasted",
      critical: false,
    },
    {
      testId: "headline-speed",
      value: formatSignedAdaptive(speedPerDay, u ? `${u}/day` : "per day"),
      caption: "speed of drift",
      critical: false,
    },
  ];
  return (
    <div data-testid="headline-numbers" className="flex flex-wrap gap-10">
      {figures.map((f) => (
        <div key={f.testId} className="flex flex-col">
          <span
            data-testid={f.testId}
            data-critical={String(f.critical)}
            className={`text-2xl font-semibold tabular-nums ${f.critical ? "text-sev-critical" : "text-text"}`}
          >
            {f.value}
          </span>
          <span className="text-xs text-text-muted">{f.caption}</span>
        </div>
      ))}
    </div>
  );
}

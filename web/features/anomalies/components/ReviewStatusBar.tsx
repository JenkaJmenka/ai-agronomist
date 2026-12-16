import type { VerdictCounts } from "@/features/anomalies/lib/episodeOverview";

interface ReviewStatusBarProps {
  /** Spans per Operator Feedback verdict (`verdictCounts`). */
  readonly counts: VerdictCounts;
}

type SegmentKey = "real" | "false" | "unclear" | "not-reviewed";

interface Segment {
  readonly key: SegmentKey;
  readonly label: string;
  readonly count: number;
  readonly colour: string;
}

function segmentsOf(counts: VerdictCounts): Segment[] {
  return [
    { key: "real", label: "Real", count: counts.real, colour: "var(--sev-critical)" },
    { key: "false", label: "False", count: counts.false, colour: "var(--sev-ok)" },
    { key: "unclear", label: "Unclear", count: counts.unclear, colour: "var(--sev-warning)" },
    {
      key: "not-reviewed",
      label: "Not reviewed",
      count: counts.notReviewed,
      colour: "var(--chart-8)",
    },
  ];
}

/** Bar C (ADR-076 D4/D5): episodes per review verdict, one stacked bar and a legend. */
export function ReviewStatusBar({ counts }: ReviewStatusBarProps) {
  const segments = segmentsOf(counts);
  const total = segments.reduce((sum, s) => sum + s.count, 0);
  const summary = segments.map((s) => `${s.label} ${s.count}`).join(", ");

  return (
    <div data-testid="review-status-bar" className="flex flex-col gap-2">
      <div
        role="img"
        aria-label={`Review status: ${summary}`}
        data-testid="review-status-track"
        className="flex h-3 w-full overflow-hidden rounded-control border border-border"
      >
        {total > 0 &&
          segments
            .filter((s) => s.count > 0)
            .map((s) => (
              <div
                key={s.key}
                data-testid={`review-status-segment-${s.key}`}
                className="h-full"
                style={{ width: `${(100 * s.count) / total}%`, background: s.colour }}
              />
            ))}
      </div>
      <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-text-muted">
        {segments.map((s) => (
          <li
            key={s.key}
            data-testid={`review-status-${s.key}`}
            className="flex items-center gap-1.5"
          >
            <span
              aria-hidden="true"
              className="inline-block size-2.5 rounded-sm"
              style={{ background: s.colour }}
            />
            <span>{s.label}</span>
            <span className="font-medium text-text tabular-nums">{s.count}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

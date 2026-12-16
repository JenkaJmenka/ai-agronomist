import {
  type DetectorWeekMatrix as DetectorWeekMatrixData,
  detectorLabel,
  shadeLevel,
} from "@/features/anomalies/lib/episodeOverview";

interface DetectorWeekMatrixProps {
  /** Rows already sorted by `detectorWeekMatrix`; rendered in that order. */
  readonly matrix: DetectorWeekMatrixData;
}

/** Accent share of the fill per shade level 1..4 (level 0 has no fill). */
const LEVEL_PERCENT = [0, 25, 45, 70, 95] as const;

function cellStyle(level: number): { background: string } | undefined {
  if (level <= 0) return undefined;
  const percent = LEVEL_PERCENT[Math.min(4, level)];
  return { background: `color-mix(in srgb, var(--accent) ${percent}%, transparent)` };
}

/** View D (ADR-076 D4/D5): episodes per detector and ISO week (Monday start, UTC). */
export function DetectorWeekMatrix({ matrix }: DetectorWeekMatrixProps) {
  const { weeks, rows } = matrix;
  if (rows.length === 0) {
    return (
      <p data-testid="detector-week-matrix-empty" className="text-sm text-text-muted">
        No episodes in this window
      </p>
    );
  }
  const max = rows.reduce((m, row) => Math.max(m, ...row.counts), 0);

  return (
    <div className="overflow-x-auto">
      <table data-testid="detector-week-matrix" className="text-xs tabular-nums">
        <caption className="sr-only">
          Episodes per detector and week (weeks start Monday, UTC)
        </caption>
        <thead>
          <tr className="text-text-muted">
            <th scope="col" className="px-2 py-1 text-left font-medium">
              Detector
            </th>
            {weeks.map((week) => (
              <th
                key={week}
                scope="col"
                data-testid="detector-week-matrix-week"
                className="px-2 py-1 text-right font-medium whitespace-nowrap"
              >
                {week}
              </th>
            ))}
            <th scope="col" className="px-2 py-1 text-right font-medium">
              Total
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr
              key={row.detector}
              data-testid="detector-week-matrix-row"
              className="border-t border-border"
            >
              <th scope="row" className="px-2 py-1 text-left font-normal whitespace-nowrap">
                {detectorLabel(row.detector)}
              </th>
              {weeks.map((week, i) => {
                const count = row.counts[i] ?? 0;
                const level = shadeLevel(count, max);
                return (
                  <td
                    key={week}
                    data-testid="detector-week-matrix-cell"
                    data-level={level}
                    className="px-2 py-1 text-right"
                    style={cellStyle(level)}
                  >
                    {count}
                  </td>
                );
              })}
              <td
                data-testid="detector-week-matrix-total"
                className="px-2 py-1 text-right font-medium"
              >
                {row.total}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

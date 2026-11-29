"use client";

import type { DriftReplayOnset } from "@/features/drift-watch/api/driftWatch";
import type { PlotRect } from "@/features/drift-watch/components/DriftEpisodeBands";

interface DriftReplayOnsetTicksProps {
  readonly onsets: readonly DriftReplayOnset[];
  readonly xMin: number;
  readonly xMax: number;
  readonly rect: PlotRect | null;
}

/**
 * Faint dashed vertical ticks for replay onsets that are not matched to a
 * stored episode (reason "in_sample" or "unmatched"). Rendered as a DOM
 * overlay on top of the uPlot plot area, pointer-events-none so the chart
 * cursor keeps working. Always mounts its outer container so callers can
 * assert on data-testid="replay-onset-ticks" when the toggle is on.
 */
export function DriftReplayOnsetTicks({ onsets, xMin, xMax, rect }: DriftReplayOnsetTicksProps) {
  const span = xMax - xMin;

  const ticks =
    rect && span > 0
      ? onsets.flatMap((onset) => {
          const ts = Date.parse(onset.ts) / 1000;
          const frac = (ts - xMin) / span;
          if (frac < 0 || frac > 1) return [];
          return [{ key: `${onset.ts}:${onset.direction}`, frac }];
        })
      : [];

  return (
    <div
      className="pointer-events-none absolute inset-0"
      data-testid="replay-onset-ticks"
      style={
        rect
          ? { left: rect.left, top: rect.top, width: rect.width, height: rect.height }
          : undefined
      }
    >
      {ticks.map((tick) => (
        <div
          key={tick.key}
          data-testid="replay-onset-tick"
          title="replay alarm — not a recorded episode"
          className="absolute inset-y-0 w-px border-l border-dashed border-text-muted opacity-40"
          style={{ left: `${tick.frac * 100}%` }}
        />
      ))}
    </div>
  );
}

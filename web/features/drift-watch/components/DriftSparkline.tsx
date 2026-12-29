"use client";

import { useMemo } from "react";

import { Skeleton } from "@/components/ui/Skeleton";
import { useDriftWatchSeries } from "@/features/drift-watch/hooks/useDriftWatch";
import { sparklinePath, sparklineSpan, zeroY } from "@/features/drift-watch/lib/sparkline";
import { useScope } from "@/lib/useScope";

const WIDTH = 240;
const HEIGHT = 56;
/** ADR-088 D4: the panel's 13-week input mode uses the same query key, so the cache is shared. */
const SPARKLINE_WEEKS = 13;

interface DriftSparklineProps {
  readonly inputId: string;
  readonly channel: string;
  /** The episode's span: onset (or first detection) to last confirmation. */
  readonly spanFrom: string;
  readonly spanTo: string;
}

function NoSparkline({ reason }: { readonly reason: string }) {
  return (
    <span className="text-text-muted" title={reason} data-testid="sparkline-none">
      —
    </span>
  );
}

/** 13-week deviation sparkline of one input with this episode's span shaded (ADR-088 D4). */
export function DriftSparkline({ inputId, channel, spanFrom, spanTo }: DriftSparklineProps) {
  const { tenant, gh } = useScope();
  const query = useDriftWatchSeries(tenant, gh, inputId, SPARKLINE_WEEKS, true, null);
  const series = query.data;

  const geometry = useMemo(() => {
    if (!series || series.reason) return null;
    const win = { startMs: Date.parse(series.window_start), endMs: Date.parse(series.window_end) };
    const points = series.points.map((p) => ({ ts: p.ts, value: p.dev }));
    const path = sparklinePath(points, win, WIDTH, HEIGHT);
    if (path == null) return null;
    return {
      path,
      zero: zeroY(points, HEIGHT),
      span: sparklineSpan(spanFrom, spanTo, win, WIDTH),
    };
  }, [series, spanFrom, spanTo]);

  if (query.isPending) {
    return (
      <div data-testid="sparkline-loading">
        <Skeleton className="h-14 w-[240px]" />
      </div>
    );
  }
  if (query.isError) return <NoSparkline reason={query.error.message} />;
  if (series?.reason) return <NoSparkline reason={series.reason} />;
  if (!geometry) return <NoSparkline reason="No deviation data in the last 13 weeks" />;

  return (
    <svg
      role="img"
      aria-label={`Deviation of ${channel}, last 13 weeks`}
      data-testid="drift-sparkline"
      width={WIDTH}
      height={HEIGHT}
      viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
      preserveAspectRatio="none"
      className="block"
    >
      {geometry.span ? (
        <rect
          data-testid="sparkline-span"
          x={geometry.span.x}
          y={0}
          width={geometry.span.w}
          height={HEIGHT}
          style={{ fill: "color-mix(in srgb, var(--sev-warning) 24%, transparent)" }}
        />
      ) : null}
      {geometry.zero != null ? (
        <line
          data-testid="sparkline-zero"
          x1={0}
          x2={WIDTH}
          y1={geometry.zero}
          y2={geometry.zero}
          style={{ stroke: "var(--chart-grid)" }}
          strokeWidth={1}
          vectorEffect="non-scaling-stroke"
        />
      ) : null}
      <path
        data-testid="sparkline-path"
        d={geometry.path}
        style={{ stroke: "var(--chart-1)", fill: "none" }}
        strokeWidth={1.25}
        strokeLinejoin="round"
        vectorEffect="non-scaling-stroke"
      />
    </svg>
  );
}

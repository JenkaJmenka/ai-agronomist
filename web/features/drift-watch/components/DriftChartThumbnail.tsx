"use client";

import { useMemo } from "react";

import { Skeleton } from "@/components/ui/Skeleton";
import {
  type DriftSeries,
  type DriftSeriesPoint,
  seriesWindow,
} from "@/features/drift-watch/api/driftWatch";
import type { DriftFocus } from "@/features/drift-watch/hooks/useDriftDeepLink";
import {
  useDriftWatchSeries,
  useDriftWatchSeriesRange,
} from "@/features/drift-watch/hooks/useDriftWatch";
import {
  chartMode,
  type EpisodeRibbon,
  episodeRibbons,
  RIBBON_LABEL_TOKEN,
} from "@/features/drift-watch/lib/driftChartData";
import { type ChartWindow, RAW_MAX_WINDOW_MS } from "@/features/drift-watch/lib/driftChartWindow";
import { MEAN_SPAN_MS, meanPoints } from "@/features/drift-watch/lib/driftSmoothing";
import {
  areaBetweenPath,
  linePaths,
  type MiniColumn,
  sharedRange,
  valueY,
} from "@/features/drift-watch/lib/miniChart";
import { useScope } from "@/lib/useScope";

/** The panel's series: the table sparkline's 13-week query, so the cache is shared (ADR-117 L4). */
const THUMBNAIL_WEEKS = 13;
/** viewBox units; the SVG is stretched to 100 % of the panel's width. */
const VIEW_WIDTH = 400;
const VIEW_HEIGHT = 120;
const RIBBON_HEIGHT = 4;
/** The plot sits below the ribbon so the bar never covers a line. */
const PLOT_TOP = RIBBON_HEIGHT + 2;
const PLOT_HEIGHT = VIEW_HEIGHT - PLOT_TOP;

const FILL = "color-mix(in srgb, var(--sev-warning) 24%, transparent)";

interface DriftChartThumbnailProps {
  readonly inputId: string;
  readonly channel: string;
  readonly focus: Pick<DriftFocus, "episodeKey" | "episodeTs"> | null;
}

interface Geometry {
  readonly mode: "paired" | "deviation";
  readonly lines: readonly (string | null)[];
  readonly area: string | null;
  readonly zeroY: number | null;
  readonly ribbon: EpisodeRibbon | null;
}

const finite = (v: number | null | undefined): number | null =>
  typeof v === "number" && Number.isFinite(v) ? v : null;

/**
 * The 24 h mean points, empty in the first MEAN_SPAN_MS after the first reading. The thumbnail
 * always starts at its series' start, where a mean over 18-24 h still holds part of a daily swing
 * and would draw a hook at the left edge (found in DK-7).
 */
function fullDayMeans(points: readonly DriftSeriesPoint[], times: readonly number[]) {
  const firstMs = times.reduce(
    (lo, t) => (Number.isFinite(t) && t < lo ? t : lo),
    Number.POSITIVE_INFINITY,
  );
  return meanPoints(points, times).map((p, i) =>
    times[i] - firstMs < MEAN_SPAN_MS ? { ...p, target: null, reference: null } : p,
  );
}

function geometryOf(series: DriftSeries, inputId: string, highlightKey: string | null) {
  const startMs = Date.parse(series.window_start);
  const endMs = Date.parse(series.window_end);
  if (!(endMs > startMs) || series.points.length === 0) return null;
  const win = { startMs, endMs };
  const times = series.points.map((p) => Date.parse(p.ts));
  const mode = chartMode(series);
  // Hourly lines of 13 weeks paint a solid block in 400 units: a span wider than 3 weeks draws
  // the trailing 24 h mean, as the main chart does (ADR-117 A2, A3).
  const paired =
    mode === "paired" && endMs - startMs > RAW_MAX_WINDOW_MS
      ? fullDayMeans(series.points, times)
      : series.points;
  const columns: MiniColumn[] =
    mode === "paired"
      ? [paired.map((p) => finite(p.target)), paired.map((p) => finite(p.reference))]
      : [series.points.map((p) => finite(p.dev)), series.points.map(() => 0)];
  // In deviation mode the second column is the zero line, so zero is always in the range.
  const range = sharedRange(columns);
  if (!range || !columns[0].some((v) => v !== null)) return null;
  const lines = linePaths(columns, times, win, VIEW_WIDTH, PLOT_HEIGHT);
  const area = areaBetweenPath(columns[0], columns[1], times, win, VIEW_WIDTH, PLOT_HEIGHT, range);
  const ribbon =
    highlightKey === null
      ? null
      : (episodeRibbons(
          inputId,
          series.episodes,
          { fromMs: startMs, toMs: endMs },
          highlightKey,
        ).find((r) => r.highlighted) ?? null);
  return {
    mode,
    lines,
    area,
    zeroY: mode === "deviation" ? valueY(0, range, PLOT_HEIGHT) : null,
    ribbon,
  } satisfies Geometry;
}

/**
 * The 13 weeks around an episode outside the shared series (ADR-117 L4), anchored on that
 * series' window_end as `fetchDriftWatchSeries` does; null when the shared series holds the
 * episode (or there is none, or it is not loaded yet).
 */
function focusedRange(
  shared: DriftSeries | undefined,
  episodeTs: string | null,
): ChartWindow | null {
  if (!shared || shared.reason || !episodeTs) return null;
  const focusMs = Date.parse(episodeTs);
  if (!Number.isFinite(focusMs)) return null;
  const startMs = Date.parse(shared.window_start);
  const endMs = Date.parse(shared.window_end);
  if (startMs <= focusMs && focusMs <= endMs) return null;
  const win = seriesWindow(endMs, THUMBNAIL_WEEKS, focusMs);
  return win ? { fromMs: win.startMs, toMs: win.endMs } : null;
}

function NoThumbnail({ reason }: { readonly reason: string }) {
  return (
    <p className="text-sm text-text-muted" title={reason} data-testid="thumbnail-none">
      —
    </p>
  );
}

const lineProps = {
  fill: "none",
  strokeWidth: 1.5,
  strokeLinejoin: "round",
  vectorEffect: "non-scaling-stroke",
} as const;

/**
 * A small, non-interactive picture of the main drift chart for the side panel (ADR-117 D10, A3):
 * target and reference with the gap filled for a paired input (their 24 h mean over a span
 * longer than 3 weeks), else the deviation with its zero line; the open episode as a thin bar.
 */
export function DriftChartThumbnail({ inputId, channel, focus }: DriftChartThumbnailProps) {
  const { tenant, gh } = useScope();
  // The sparkline's series first; a second request only for an episode outside it.
  const shared = useDriftWatchSeries(tenant, gh, inputId, THUMBNAIL_WEEKS, true, null);
  const range = focusedRange(shared.data, focus?.episodeTs ?? null);
  const focused = useDriftWatchSeriesRange(tenant, gh, inputId, range, range !== null);
  const query = range ? focused : shared;
  const series = query.data;
  const highlightKey = focus?.episodeKey ?? null;
  const geometry = useMemo(
    () => (series && !series.reason ? geometryOf(series, inputId, highlightKey) : null),
    [series, inputId, highlightKey],
  );

  if (query.isPending) {
    return (
      <div data-testid="thumbnail-loading">
        <Skeleton className="h-[120px] w-full" />
      </div>
    );
  }
  if (query.isError) return <NoThumbnail reason={query.error.message} />;
  if (series?.reason) return <NoThumbnail reason={series.reason} />;
  if (!geometry) return <NoThumbnail reason="No data in the last 13 weeks" />;

  const [first, second] = geometry.lines;
  const paired = geometry.mode === "paired";
  return (
    <svg
      role="img"
      aria-label={`Drift chart of ${channel}, last 13 weeks`}
      data-testid="drift-thumbnail"
      data-mode={geometry.mode}
      width="100%"
      height={VIEW_HEIGHT}
      viewBox={`0 0 ${VIEW_WIDTH} ${VIEW_HEIGHT}`}
      preserveAspectRatio="none"
      className="block"
    >
      <g transform={`translate(0 ${PLOT_TOP})`}>
        {geometry.area ? (
          <path data-testid="thumbnail-area" d={geometry.area} style={{ fill: FILL }} />
        ) : null}
        {geometry.zeroY !== null ? (
          <line
            data-testid="thumbnail-zero"
            x1={0}
            x2={VIEW_WIDTH}
            y1={geometry.zeroY}
            y2={geometry.zeroY}
            style={{ stroke: "var(--chart-grid)" }}
            strokeWidth={1}
            vectorEffect="non-scaling-stroke"
          />
        ) : null}
        {paired && second ? (
          <path
            data-testid="thumbnail-reference"
            d={second}
            style={{ stroke: "var(--chart-2)" }}
            strokeDasharray="4 3"
            {...lineProps}
          />
        ) : null}
        {first ? (
          <path
            data-testid={paired ? "thumbnail-target" : "thumbnail-dev"}
            d={first}
            style={{ stroke: "var(--chart-1)" }}
            {...lineProps}
          />
        ) : null}
      </g>
      {geometry.ribbon ? (
        <rect
          data-testid="thumbnail-ribbon"
          data-label={geometry.ribbon.label}
          x={geometry.ribbon.left * VIEW_WIDTH}
          y={0}
          width={geometry.ribbon.width * VIEW_WIDTH}
          height={RIBBON_HEIGHT}
          style={{ fill: RIBBON_LABEL_TOKEN[geometry.ribbon.label] }}
        />
      ) : null}
    </svg>
  );
}

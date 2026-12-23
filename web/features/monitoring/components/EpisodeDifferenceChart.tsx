"use client";

import { type CSSProperties, useMemo, useRef } from "react";
import type uPlot from "uplot";

import { chartTokens } from "@/components/charts/chartTheme";
import { drawEpisodeBand } from "@/components/charts/episodeBand";
import { UPlotChart } from "@/components/charts/UPlotChart";
import type { DetectorSeries } from "@/features/anomalies/api/detectorEvidence";
import { formatNumber } from "@/features/anomalies/lib/formatEvidence";
import type { AnomalyBand } from "@/features/monitoring/lib/anomalyBands";
import {
  differenceXRange,
  toDifferenceData,
  tokenWithAlpha,
} from "@/features/monitoring/lib/differenceSeries";

/** Alpha of the clean band fill: the lines and the episode span must stay readable through it. */
const CLEAN_BAND_ALPHA = 0.14;
const CHART_HEIGHT = 220;

/** Series indices in the aligned data: [xs, residual, centre, lower, upper]. */
const LOWER_INDEX = 3;
const UPPER_INDEX = 4;

interface EpisodeDifferenceChartProps {
  readonly series: DetectorSeries;
  readonly episodeBand: AnomalyBand | null;
}

function formatCalibratedTo(value: string | null): string | null {
  if (value === null) return null;
  const date = new Date(value);
  return Number.isFinite(date.getTime()) ? date.toISOString().slice(0, 10) : value;
}

type SwatchKind = "solid" | "dashed" | "fill" | "episode";

/** Legend marks through the existing CSS custom properties; no new Tailwind token. */
const SWATCH: Record<SwatchKind, { className: string; style: CSSProperties }> = {
  solid: { className: "h-0.5 w-4", style: { background: "var(--chart-1)" } },
  dashed: {
    className: "h-0 w-4 border-t-2 border-dashed",
    style: { borderColor: "var(--chart-8)" },
  },
  fill: {
    className: "h-2.5 w-4 border-y",
    style: {
      borderColor: "var(--chart-8)",
      background: "color-mix(in srgb, var(--chart-8) 15%, transparent)",
    },
  },
  episode: {
    className: "h-2.5 w-4 border-x border-sev-warning",
    style: { background: "color-mix(in srgb, var(--sev-warning) 15%, transparent)" },
  },
};

function LegendSwatch({ kind }: { readonly kind: SwatchKind }) {
  const { className, style } = SWATCH[kind];
  return <span aria-hidden="true" className={`inline-block ${className}`} style={style} />;
}

/**
 * The difference a pair check judged, with its clean centre and band, over the page window
 * (ADR-099 D6). The episode span is painted by the same function as on the main chart. Shape
 * only: no detector id, no channel name.
 */
export function EpisodeDifferenceChart({ series, episodeBand }: EpisodeDifferenceChartProps) {
  const episodeBandRef = useRef(episodeBand);
  episodeBandRef.current = episodeBand;

  const xRange = useMemo(() => differenceXRange(series), [series]);
  const xMin = xRange?.[0] ?? null;
  const xMax = xRange?.[1] ?? null;
  const episodeStart = episodeBand?.[0] ?? null;
  const episodeEnd = episodeBand?.[1] ?? null;
  // A fresh outer array on a new episode span makes UPlotChart redraw (setData) without a rebuild.
  const data = useMemo(
    () => [...toDifferenceData(series.points)] as uPlot.AlignedData,
    [series.points, episodeStart, episodeEnd],
  );

  const options = useMemo((): Omit<uPlot.Options, "width" | "height"> => {
    // Functions, not resolved strings: uPlot evaluates them per draw, so a theme flip repaints.
    const bandLine = { stroke: () => chartTokens().chart8, width: 1, spanGaps: false };
    return {
      series: [
        {},
        { label: "Difference", stroke: () => chartTokens().chart1, width: 1.5, spanGaps: false },
        {
          label: "Clean centre",
          stroke: () => chartTokens().chart8,
          width: 1,
          dash: [6, 4],
          spanGaps: false,
        },
        { label: "Lower", ...bandLine },
        { label: "Upper", ...bandLine },
      ],
      bands: [
        {
          series: [UPPER_INDEX, LOWER_INDEX],
          fill: () => tokenWithAlpha(chartTokens().chart8, CLEAN_BAND_ALPHA),
        },
      ],
      scales: {
        x: {
          time: true,
          ...(xMin !== null && xMax !== null
            ? { range: (): uPlot.Range.MinMax => [xMin, xMax] }
            : {}),
        },
      },
      axes: [{}, { size: 56 }],
      legend: { show: false },
      hooks: {
        drawClear: [
          (u: uPlot) => {
            const episode = episodeBandRef.current;
            if (episode !== null) drawEpisodeBand(u, episode);
          },
        ],
      },
    };
  }, [xMin, xMax]);

  const calibratedTo = formatCalibratedTo(series.calibrated_to);

  return (
    <div className="space-y-2">
      {series.residual_description ? (
        <p className="text-sm text-text" data-testid="difference-description">
          {series.residual_description}
        </p>
      ) : null}
      <ul
        className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-text-muted"
        data-testid="difference-legend"
      >
        <li className="flex items-center gap-1.5">
          <LegendSwatch kind="solid" />
          Difference
        </li>
        <li className="flex items-center gap-1.5">
          <LegendSwatch kind="dashed" />
          Clean centre
        </li>
        <li className="flex items-center gap-1.5">
          <LegendSwatch kind="fill" />
          Clean band (k = {series.k === null ? "—" : formatNumber(series.k)})
        </li>
        <li className="flex items-center gap-1.5">
          <LegendSwatch kind="episode" />
          Episode
        </li>
      </ul>
      <div
        data-testid="episode-difference-chart"
        role="img"
        aria-label="Difference of the checked sensors with its clean band"
      >
        <UPlotChart data={data} options={options} height={CHART_HEIGHT} />
      </div>
      <div className="space-y-0.5 text-xs text-text-muted">
        <p data-testid="difference-band-source">
          Band from the current calibration
          {calibratedTo !== null ? ` (calibrated to ${calibratedTo})` : ""}.
        </p>
        {series.window_clamped ? (
          <p data-testid="difference-clamped">The window was shortened around the episode.</p>
        ) : null}
        {series.downsampled ? (
          <p data-testid="difference-downsampled">Thinned for display.</p>
        ) : null}
      </div>
    </div>
  );
}

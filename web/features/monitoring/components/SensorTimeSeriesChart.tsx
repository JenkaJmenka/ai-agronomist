"use client";

import { useMemo, useRef, useState } from "react";
import type uPlot from "uplot";

import { ChartResetButton } from "@/components/charts/ChartResetButton";
import { chartTokens } from "@/components/charts/chartTheme";
import { drawEpisodeBand } from "@/components/charts/episodeBand";
import {
  createRangeSelectHook,
  type RangeSelectHandler,
  SELECT_ONLY_CURSOR,
} from "@/components/charts/rangeSelect";
import { type ChartViewWindow, UPlotChart } from "@/components/charts/UPlotChart";
import type { SensorRow } from "@/features/monitoring/api/readings";
import { type AnomalyBand, computeAnomalyBands } from "@/features/monitoring/lib/anomalyBands";
import {
  computeAxisLayout,
  NORMALIZED_SCALE,
  normalizeSeries,
} from "@/features/monitoring/lib/chartAxes";
import { CHART_COLOR_COUNT, channelColor } from "@/lib/colors";

interface SensorTimeSeriesChartProps {
  readonly rows: SensorRow[];
  readonly channels: string[];
  /** Channel visibility — toggled client-side, no refetch (<300 ms budget). */
  readonly visible: ReadonlySet<string>;
  /** Rows scoring at/above this get a red background band on the chart. */
  readonly threshold: number;
  /** Drag-selection / pan / zoom / reset update the URL window. */
  readonly onRangeSelect?: RangeSelectHandler;
  /** Local chart zoom from table row selection (does not change the table). */
  readonly viewWindow?: ChartViewWindow | null;
  /** When false, skip anomaly time bands (jump sensors inactive / wrong page). */
  readonly showAnomalyBands?: boolean;
  /** Jump-focus channels currently visible — narrows which runs band. */
  readonly anomalyFocusVisible?: readonly string[];
  /** Detector-attributed sensors keyed by reading timestamp. */
  readonly affectedByTimestamp?: ReadonlyMap<string, readonly string[]>;
  /**
   * Scope key for the chart baseline (e.g. `"monitoring:acme:gh1"`).
   * Passed to ChartResetButton and UPlotChart so Reset and double-click
   * never restore another page's or scope's window.
   */
  readonly scopeKey: string;
  /**
   * Episode span carried by a Monitoring jump (unix seconds, ADR-099 D2).
   * Painted regardless of threshold, score-band switches and channel focus.
   */
  readonly episodeBand?: AnomalyBand | null;
}

/** Paints translucent bands behind the series over anomalous time spans. */
function drawAnomalyBands(u: uPlot, bands: AnomalyBand[]): void {
  const { ctx, bbox } = u;
  ctx.save();
  // Read per draw (not memoized) so a theme flip repaints the band.
  ctx.fillStyle = chartTokens().anomalyBand;
  for (const [start, end] of bands) {
    const left = Math.max(u.valToPos(start, "x", true), bbox.left);
    const right = Math.min(u.valToPos(end, "x", true), bbox.left + bbox.width);
    if (right > left) ctx.fillRect(left, bbox.top, right - left, bbox.height);
  }
  ctx.restore();
}

export function SensorTimeSeriesChart({
  rows,
  channels,
  visible,
  threshold,
  onRangeSelect,
  viewWindow = null,
  showAnomalyBands = true,
  anomalyFocusVisible,
  affectedByTimestamp,
  scopeKey,
  episodeBand = null,
}: SensorTimeSeriesChartProps) {
  // Only matters with 3+ visible units; then one axis of 0–100 % per series range.
  const [normalize, setNormalize] = useState(true);
  const layout = useMemo(
    () => computeAxisLayout(channels, visible, normalize),
    [channels, visible, normalize],
  );
  const normalized = layout.mode === "normalized";

  const data = useMemo(() => {
    const xs = rows.map((r) => new Date(r.timestamp).getTime() / 1000);
    const series = channels.map((ch) => {
      const raw = rows.map((r) => {
        const v = r[ch];
        return typeof v === "number" ? v : null;
      });
      return normalized ? normalizeSeries(raw) : raw;
    });
    return [xs, ...series] as uPlot.AlignedData;
  }, [rows, channels, normalized]);

  const bands = useMemo(
    () =>
      computeAnomalyBands(rows, threshold, {
        enabled: showAnomalyBands,
        focusVisible: anomalyFocusVisible,
        affectedByTimestamp,
      }),
    [rows, threshold, showAnomalyBands, anomalyFocusVisible, affectedByTimestamp],
  );

  // Keep draw/select hooks stable so live ticks do not rebuild uPlot options.
  const bandsRef = useRef(bands);
  bandsRef.current = bands;
  const episodeBandRef = useRef(episodeBand);
  episodeBandRef.current = episodeBand;
  // UPlotChart redraws on a new data identity (setData); a fresh outer array
  // with the same series repaints the episode band without rebuilding options.
  const episodeStart = episodeBand?.[0] ?? null;
  const episodeEnd = episodeBand?.[1] ?? null;
  const chartData = useMemo(() => [...data] as uPlot.AlignedData, [data, episodeStart, episodeEnd]);
  const onRangeSelectRef = useRef(onRangeSelect);
  onRangeSelectRef.current = onRangeSelect;

  const channelsKey = channels.join("\0");
  const canSelectRange = Boolean(onRangeSelect);
  const seriesVisibility = useMemo(
    () => channels.map((ch) => visible.has(ch)),
    [channels, visible],
  );

  const options = useMemo(
    () => ({
      series: [
        {},
        ...channels.map((ch, i) => ({
          label: ch,
          // Function, not a resolved string: uPlot re-evaluates this on every
          // draw, so channelColor's theme lookup follows a theme toggle
          // instead of freezing at whatever was active when options built.
          stroke: () => channelColor(i),
          scale: layout.scaleByChannel[i],
          width: 1.5,
          // Past the 8-slot palette, repeat chart1..8 dashed rather than add
          // more hues — CHART_COLOR_COUNT is the single source for the wrap.
          ...(i >= CHART_COLOR_COUNT ? { dash: [6, 4] } : {}),
          // Do not bridge multi-minute gaps — live lookback often has sparse
          // history and connecting them flattens the left side of the chart.
          spanGaps: false,
        })),
      ],
      scales: Object.fromEntries(
        layout.axes.map((a): [string, uPlot.Scale] => [
          a.scale,
          a.scale === NORMALIZED_SCALE ? { range: [-5, 105] } : {},
        ]),
      ),
      axes: [
        {},
        ...layout.axes.map((a) => {
          const sole = a.soleChannelIndex;
          return {
            scale: a.scale,
            side: a.side === "left" ? 3 : 1,
            label: a.label,
            labelSize: 18,
            size: 56,
            // Axis takes its line colour when one channel uses it (live per draw).
            ...(sole !== null ? { stroke: () => channelColor(sole) } : {}),
            // Only the left axis draws the grid, so lines do not double up.
            ...(a.side === "right" ? { grid: { show: false } } : {}),
          };
        }),
      ],
      legend: { show: false },
      ...(canSelectRange ? { cursor: SELECT_ONLY_CURSOR } : {}),
      hooks: {
        drawClear: [
          (u: uPlot) => {
            // Only anomaly time spans — never the full-height optimal setpoint
            // wash (light [0,1000] covered the entire plot).
            drawAnomalyBands(u, bandsRef.current);
            const episode = episodeBandRef.current;
            if (episode !== null) drawEpisodeBand(u, episode);
          },
        ],
        ...(canSelectRange
          ? {
              setSelect: [
                createRangeSelectHook((from, to) => {
                  onRangeSelectRef.current?.(from, to);
                }),
              ],
            }
          : {}),
      },
    }),
    // channelsKey keeps options stable when the channels array identity churns.
    // Visibility is applied via seriesVisibility → setSeries (not options).
    [channels, channelsKey, canSelectRange, layout],
  );

  if (rows.length === 0) return null;
  return (
    <div className="space-y-2" data-episode-band={episodeBand !== null ? "true" : undefined}>
      {onRangeSelect || layout.overflow ? (
        <div className="flex items-center justify-end gap-4">
          {layout.overflow ? (
            <label className="flex items-center gap-2 text-sm text-text-muted">
              <input
                type="checkbox"
                checked={normalize}
                onChange={(e) => setNormalize(e.target.checked)}
              />
              Normalize 0–100%
            </label>
          ) : null}
          {onRangeSelect ? <ChartResetButton scopeKey={scopeKey} /> : null}
        </div>
      ) : null}
      <UPlotChart
        data={chartData}
        options={options}
        height={320}
        onWindowChange={onRangeSelect}
        chartBaselineScopeKey={scopeKey}
        viewWindow={viewWindow}
        seriesVisibility={seriesVisibility}
      />
    </div>
  );
}

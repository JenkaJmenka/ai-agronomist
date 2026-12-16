"use client";

import { type ReactNode, useState } from "react";

import { Button } from "@/components/ui/Button";
import { ExportCsvButton } from "@/components/ui/ExportCsvButton";
import { RefetchingBlock } from "@/components/ui/RefetchingBlock";
import { Skeleton } from "@/components/ui/Skeleton";
import { paginateItems, TABLE_PAGE_SIZE, TablePagination } from "@/components/ui/TablePagination";
import { TableViewBar } from "@/components/ui/TableViewBar";
import { useTableView } from "@/components/ui/useTableView";
import { ANOMALY_EPISODE_MAX, type AnomalyEpisode } from "@/features/anomalies/api/episodes";
import { DriftInfoSection } from "@/features/anomalies/components/DriftInfoSection";
import { EpisodeRow } from "@/features/anomalies/components/EpisodeRow";
import { ExplanationPanel } from "@/features/anomalies/components/ExplanationPanel";
import { useAnomalyEpisodes } from "@/features/anomalies/hooks/useAnomalyEpisodes";
import { useDriftWatchHref } from "@/features/anomalies/hooks/useDriftWatchHref";
import { useOpenExplanation } from "@/features/anomalies/hooks/useOpenExplanation";
import { fetchErrorHint } from "@/features/anomalies/lib/classifyFetchError";
import { hasNoSamples } from "@/features/anomalies/lib/episodeKind";
import { EPISODE_TABLE_VIEW } from "@/features/anomalies/lib/episodeTableView";
import type { Setpoints } from "@/features/monitoring/hooks/useSetpoints";
import { windowFromSelectedTimestamps } from "@/lib/selectionWindow";
import type { SelectionWindowHandler } from "@/lib/useTimestampRowSelection";

interface EpisodeTableProps {
  readonly windowStart: string | null;
  readonly windowEnd: string | null;
  readonly threshold: number;
  /** When set, the explicit "Zoom to span" control on each episode is shown. */
  readonly onWindowSelect?: SelectionWindowHandler;
  /**
   * Rendered instead of an error when /anomalies/episodes is unreachable.
   *
   * The web and api services deploy independently, so the UI can ship ahead of
   * the endpoint it calls. Without this the anomalies page is a dead end during
   * that window; with it the page silently serves the per-sample view until the
   * API catches up.
   */
  readonly fallback?: ReactNode;
  /**
   * Exact flagged-row count for the window, from the same source as the page
   * header (G2 /readings/anomalies-in-window) — reused here rather than this
   * endpoint's own `anomaly_count` so the two numbers on screen can never
   * drift apart from independent cache timing. Null while unresolved.
   */
  readonly anomalyCount: number | null;
  /**
   * Effective setpoints — passed through to EpisodeSummary and EpisodeSampleRow
   * so they can show inline setpoint context alongside detector reasoning.
   */
  readonly setpoints?: Setpoints;
}

export const EXPORT_HEADERS = [
  "start",
  "end",
  "duration_seconds",
  "channel",
  "direction",
  "samples",
  "peak_score",
  "first_value",
  "peak_value",
  "trend",
  "headline",
  "detector",
  "severity",
  "verdict",
] as const;

/**
 * Chart focus for an episode: its whole span, not a single instant.
 *
 * A one-sample episode has start === end; windowFromSelectedTimestamps pads
 * that to a usable window rather than a zero-width one.
 */
export function episodeChartWindow(
  episode: Pick<AnomalyEpisode, "start_ts" | "end_ts">,
): { from: Date; to: Date } | null {
  return windowFromSelectedTimestamps([episode.start_ts, episode.end_ts]);
}

/**
 * CSV rows, in the order given (the caller passes the filtered, sorted rows of
 * all pages, ADR-087 D8); a record-backed episode's placeholder count and score are left empty. */
export function buildExportRows(episodes: readonly AnomalyEpisode[]): unknown[][] {
  return episodes.map((e) => [
    e.start_ts,
    e.end_ts,
    e.duration_seconds ?? "",
    e.channel,
    e.direction ?? "",
    hasNoSamples(e) ? "" : e.sample_count,
    hasNoSamples(e) ? "" : e.peak_score,
    e.first_value ?? "",
    e.peak_value ?? "",
    e.trend,
    e.headline,
    e.detector,
    e.severity,
    e.verdict ?? "",
  ]);
}

/**
 * Merged anomaly episodes — the default Table view.
 *
 * A continuous event is one row here instead of N five-minute samples;
 * expanding it reveals the raw samples the server merged.
 *
 * Below the episode list, a separate collapsible section shows any
 * drift_info_items returned by the same endpoint. Those items are NOT
 * alerts and do not affect any counter or badge on this page.
 */
export function EpisodeTable({
  windowStart,
  windowEnd,
  threshold,
  onWindowSelect,
  fallback,
  anomalyCount,
  setpoints,
}: EpisodeTableProps) {
  const state = useAnomalyEpisodes({
    windowStart,
    windowEnd,
    threshold,
    enabled: windowStart !== null && windowEnd !== null,
  });

  const driftWatchHref = useDriftWatchHref();
  const [openRecordId, setOpenRecordId] = useOpenExplanation();
  const view = useTableView(state.episodes, EPISODE_TABLE_VIEW);
  // Any change of window, threshold, sort, filter or search returns to page 1.
  // Derived during render, so no frame shows the old page of a new list (N7).
  const resetKey = JSON.stringify([windowStart, windowEnd, threshold, view.viewKey]);
  const [page, setPage] = useState({ key: resetKey, index: 0 });
  const pageIndex = page.key === resetKey ? page.index : 0;

  // The explanation panel does not depend on the list, so it is rendered once,
  // beside whichever list body the current state produces (ADR-025 §5.1).
  const renderList = (): ReactNode => {
    if (state.isLoading) {
      return <Skeleton className="h-40 w-full" />;
    }

    if (state.isError) {
      if (fallback !== undefined) {
        return (
          <div data-testid="episode-fallback">
            <p className="mb-3 text-xs text-text-muted">
              Episode merging is unavailable right now — showing individual readings.
            </p>
            {fallback}
          </div>
        );
      }
      return (
        <p role="alert" className="py-4 text-center text-sm text-sev-critical">
          Could not load anomaly episodes ({fetchErrorHint(state.error)}).
        </p>
      );
    }

    if (state.episodes.length === 0) {
      return (
        <div className="space-y-3" data-testid="episode-empty">
          <p className="py-8 text-center text-sm text-text-muted">
            No anomaly episodes in this window.
          </p>
          <DriftInfoSection items={state.driftInfoItems} />
        </div>
      );
    }

    const {
      pageItems,
      pageIndex: safePage,
      pageCount,
    } = paginateItems(view.rows, pageIndex, TABLE_PAGE_SIZE);
    // Hitting the cap is the only signal more episodes exist — the endpoint
    // never reports an uncapped total (see ANOMALY_EPISODE_MAX).
    const isCapped = state.episodes.length >= ANOMALY_EPISODE_MAX;

    return (
      <div className="space-y-3" data-testid="episode-table">
        <TableViewBar
          view={view}
          config={EPISODE_TABLE_VIEW}
          rowLabel="episodes"
          hideClear={view.rows.length === 0}
        />
        <div className="flex flex-wrap items-center gap-2 text-xs text-text-muted tabular-nums">
          <span>
            {state.episodes.length.toLocaleString()} episode
            {state.episodes.length === 1 ? "" : "s"}
            {isCapped
              ? // Capped: the shown episodes' samples no longer add up to the
                // window total, so state the exact total separately instead of
                // claiming these episodes "merged" all of it.
                ` (top ${ANOMALY_EPISODE_MAX} by peak score — more exist)${
                  anomalyCount !== null
                    ? ` · ${anomalyCount.toLocaleString()} anomalies in this window (exact)`
                    : ""
                }`
              : anomalyCount !== null && anomalyCount > 0
                ? ` merged from ${anomalyCount.toLocaleString()} samples`
                : ""}
            {onWindowSelect ? ' · "Zoom to span" focuses the chart on an episode' : ""}
          </span>
          <span className="ml-auto">
            <ExportCsvButton
              filename="anomaly-episodes"
              headers={EXPORT_HEADERS}
              rows={buildExportRows(view.rows)}
              testId="export-episodes-csv"
            />
          </span>
        </div>

        <RefetchingBlock isRefetching={state.isRefetching} className="space-y-3">
          {view.rows.length === 0 ? (
            <div data-testid="episode-filter-empty" className="space-y-2 py-8 text-center">
              <p className="text-sm text-text-muted">No episodes match the filters.</p>
              <Button type="button" variant="secondary" size="sm" onClick={view.clearFilters}>
                Clear filters
              </Button>
            </div>
          ) : (
            <>
              {pageItems.map((episode) => (
                <EpisodeRow
                  key={episode.episode_id}
                  episode={episode}
                  setpoints={setpoints}
                  onOpenExplanation={(id) => setOpenRecordId(id)}
                  onZoomToSpan={
                    onWindowSelect
                      ? () => {
                          const win = episodeChartWindow(episode);
                          if (win) onWindowSelect(win.from, win.to);
                        }
                      : undefined
                  }
                  driftWatchHref={driftWatchHref({
                    inputId: episode.drift_input_id,
                    episode: episode.drift_first_detected_ts ?? episode.start_ts,
                  })}
                />
              ))}
              <TablePagination
                pageIndex={safePage}
                pageCount={pageCount}
                totalRows={view.rows.length}
                onPageChange={(index) => setPage({ key: resetKey, index })}
                label="episodes"
              />
            </>
          )}
        </RefetchingBlock>

        {/* Drift info items are NOT alerts. Rendered in a separate collapsible
          section below episodes so alert scanning is uninterrupted. */}
        <DriftInfoSection items={state.driftInfoItems} />
      </div>
    );
  };

  return (
    <>
      {renderList()}
      {openRecordId ? (
        <ExplanationPanel recordId={openRecordId} onClose={() => setOpenRecordId(null)} />
      ) : null}
    </>
  );
}

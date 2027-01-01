"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useCallback } from "react";

import { Skeleton } from "@/components/ui/Skeleton";
import type { DriftSeriesEpisode } from "@/features/drift-watch/api/driftWatch";
import { DriftKChart, type RibbonHref } from "@/features/drift-watch/components/DriftKChart";
import { useDriftChartSeries } from "@/features/drift-watch/hooks/useDriftChartSeries";
import { useDriftPanelTarget } from "@/features/drift-watch/hooks/useDriftPanelTarget";
import {
  useDriftWatchEpisodes,
  useDriftWatchInputs,
} from "@/features/drift-watch/hooks/useDriftWatch";
import { type ChartWindow, toIsoHour } from "@/features/drift-watch/lib/driftChartWindow";
import { DASH, directionArrow, formatTs, offsetText } from "@/features/drift-watch/lib/driftFormat";
import {
  buildDriftChartHref,
  buildDriftWatchHref,
} from "@/features/drift-watch/lib/driftWatchLink";
import { useScope } from "@/lib/useScope";

// ---------------------------------------------------------------------------
// Main body
// ---------------------------------------------------------------------------

function DriftChartPageBody() {
  const { tenant, gh } = useScope();
  // The back link keeps the list's dashboard keys (period, refresh, ...), as the panel's link does.
  const search = useSearchParams();
  const carry = new URLSearchParams(search?.toString() ?? "");
  const inputsQuery = useDriftWatchInputs(tenant, gh);
  const { episodes } = useDriftWatchEpisodes(tenant, gh);
  const { deepLink, panel } = useDriftPanelTarget(tenant, gh, inputsQuery.inputs, episodes);
  const { link } = deepLink;

  const episode = panel?.mode === "episode" ? panel.episode : null;
  const resolved = panel?.mode === "episode" || panel?.mode === "input";
  const inputId = resolved && panel ? panel.inputId : "";
  // The last 13 weeks paint first; the window alone and the year follow (ADR-117 L1).
  const { tail, windowed, year, yearBounds } = useDriftChartSeries(
    tenant,
    gh,
    inputId,
    resolved,
    episode,
  );

  const ribbonHref = useCallback<RibbonHref>(
    (ep: DriftSeriesEpisode, win: ChartWindow) =>
      buildDriftChartHref(
        { tenant, gh, inputId, episode: ep.first_detected_ts, direction: ep.direction },
        undefined,
        { from: toIsoHour(win.fromMs), to: toIsoHour(win.toMs) },
      ),
    [tenant, gh, inputId],
  );

  const backLink = (
    <Link
      href={buildDriftWatchHref(
        {
          tenant,
          gh,
          inputId: link.inputId,
          episode: link.episode,
          direction: link.direction,
        },
        carry,
      )}
      data-testid="chart-back"
      className="text-sm text-accent underline-offset-2 hover:underline"
    >
      Back to Drift Watch
    </Link>
  );

  if (!link.inputId) {
    return (
      <div className="space-y-4">
        {backLink}
        <p data-testid="chart-no-target" className="text-sm text-text-muted">
          No input selected.
        </p>
      </div>
    );
  }

  // Input-only link: the inputs list decides whether the input still exists.
  const inputsPending = !link.episode && inputsQuery.isLoading;
  if (panel?.mode === "loading" || inputsPending) {
    return (
      <div className="space-y-4" data-testid="chart-loading">
        {backLink}
        <Skeleton className="h-8 w-80" />
        <Skeleton className="h-96 w-full" />
      </div>
    );
  }

  if (!link.episode && inputsQuery.error) {
    return (
      <div className="space-y-4">
        {backLink}
        <p role="alert" className="text-sm text-sev-critical">
          Could not load the inputs: {inputsQuery.error.message}
        </p>
      </div>
    );
  }

  if (!panel || !resolved) {
    return (
      <div className="space-y-4">
        {backLink}
        <p data-testid="chart-missing" className="text-sm text-text-muted">
          This episode or input is no longer available.
        </p>
      </div>
    );
  }

  const title = episode
    ? `Episode · ${episode.target_channel} ${directionArrow(episode.direction)}`
    : `Input · ${panel.input?.target_channel ?? panel.inputId}`;
  const summary = episode
    ? [
        `First detected ${formatTs(episode.first_detected_ts)}`,
        `offset ${offsetText(episode) ?? DASH}`,
        ...(episode.ongoing ? ["ongoing"] : []),
      ].join(" · ")
    : null;
  const data = tail.data;

  return (
    <div className="space-y-6">
      <div className="space-y-2">
        {backLink}
        <h1 data-testid="chart-title" className="text-2xl font-bold">
          {title}
        </h1>
        {summary ? (
          <p data-testid="chart-summary" className="text-sm text-text-muted">
            {summary}
          </p>
        ) : null}
      </div>

      {tail.isError ? (
        <p role="alert" className="text-sm text-sev-critical">
          Could not load the chart: {tail.error.message}
        </p>
      ) : !data ? (
        <div className="space-y-4" data-testid="series-loading">
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-96 w-full" />
        </div>
      ) : data.reason ? (
        <p className="text-sm text-text-muted" data-testid="series-reason">
          {data.reason}
        </p>
      ) : data.points.length === 0 ? (
        <p className="text-sm text-text-muted" data-testid="series-empty">
          No data in this window.
        </p>
      ) : (
        <DriftKChart
          inputId={panel.inputId}
          series={data}
          episode={episode}
          highlightKey={panel.focus?.episodeKey ?? null}
          ribbonHref={ribbonHref}
          yearBounds={yearBounds}
          year={year.data ?? null}
          windowed={windowed.data ?? null}
          yearError={year.error?.message ?? null}
          windowError={windowed.error?.message ?? null}
        />
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Exported view
// ---------------------------------------------------------------------------

/** Drift chart K on its own full-width page (ADR-117 D2, section 4): one episode or input. */
export function DriftChartPageView() {
  return (
    <Suspense
      fallback={
        <div className="space-y-4">
          <Skeleton className="h-8 w-64" />
          <Skeleton className="h-96 w-full" />
        </div>
      }
    >
      <DriftChartPageBody />
    </Suspense>
  );
}

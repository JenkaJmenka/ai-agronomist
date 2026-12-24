"use client";

import { Suspense } from "react";

import { Chip } from "@/components/ui/Chip";
import { Skeleton } from "@/components/ui/Skeleton";
import { DriftEpisodesCard } from "@/features/drift-watch/components/DriftEpisodesCard";
import { DriftInputHealthCard } from "@/features/drift-watch/components/DriftInputHealthCard";
import { DriftLinkNote } from "@/features/drift-watch/components/DriftLinkNote";
import { DriftSummaryTiles } from "@/features/drift-watch/components/DriftSummaryTiles";
import { DriftWatchPanel } from "@/features/drift-watch/components/DriftWatchPanel";
import { useDriftPanel } from "@/features/drift-watch/hooks/useDriftPanel";
import { useDriftPanelTarget } from "@/features/drift-watch/hooks/useDriftPanelTarget";
import {
  useDriftWatchEpisodes,
  useDriftWatchInputs,
} from "@/features/drift-watch/hooks/useDriftWatch";
import { useScope } from "@/lib/useScope";

// ---------------------------------------------------------------------------
// Main body
// ---------------------------------------------------------------------------

function DriftWatchBody() {
  const { tenant, gh } = useScope();
  const { inputs, isLoading: inputsLoading, error: inputsErr } = useDriftWatchInputs(tenant, gh);
  const {
    episodes,
    isLoading: episodesLoading,
    error: episodesErr,
  } = useDriftWatchEpisodes(tenant, gh);
  const { openEpisode, openInput } = useDriftPanel();
  const { deepLink, panel, listMatched, linkedKey, inputOnlyId } = useDriftPanelTarget(
    tenant,
    gh,
    inputs,
    episodes,
  );

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div>
        <div className="flex items-center gap-2">
          <h1 className="text-2xl font-bold">Drift Watch</h1>
          <Chip severity="warning">Beta</Chip>
        </div>
        <p className="mt-1 text-sm text-text-muted">
          Drift watch detects slow sensor drift by comparing sensors that should agree. It needs
          about 16 weeks of history to calibrate. Inputs marked{" "}
          <span className="font-medium">shadow</span> are tracked but not yet trusted to alert.
        </p>
      </div>

      {/* The note means "the page cannot show the link": hidden when the list holds it (ADR-089 D1). */}
      {listMatched ? null : <DriftLinkNote status={deepLink.status} />}

      <DriftSummaryTiles
        inputs={inputs}
        episodes={episodes}
        isLoading={inputsLoading || episodesLoading}
      />

      <DriftEpisodesCard
        episodes={episodes}
        inputs={inputs}
        isLoading={episodesLoading}
        error={episodesErr}
        linkedKey={linkedKey}
        onOpenEpisode={openEpisode}
      />

      <DriftInputHealthCard
        inputs={inputs}
        isLoading={inputsLoading}
        error={inputsErr}
        onOpenInput={openInput}
        expandInputId={inputOnlyId}
        openInputId={inputOnlyId}
      />

      {panel ? (
        <DriftWatchPanel
          mode={panel.mode}
          episode={panel.episode}
          input={panel.input}
          inputId={panel.inputId}
          focus={panel.focus}
        />
      ) : null}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Exported view
// ---------------------------------------------------------------------------

export function DriftWatchView() {
  return (
    <Suspense
      fallback={
        <div className="mx-auto max-w-6xl space-y-4">
          <Skeleton className="h-8 w-64" />
          <Skeleton className="h-48 w-full" />
          <Skeleton className="h-48 w-full" />
        </div>
      }
    >
      <DriftWatchBody />
    </Suspense>
  );
}

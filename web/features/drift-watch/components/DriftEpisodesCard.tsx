"use client";

import type { ReactNode } from "react";
import { useMemo } from "react";

import { Button } from "@/components/ui/Button";
import { Skeleton } from "@/components/ui/Skeleton";
import type { DriftWatchEpisode, DriftWatchInput } from "@/features/drift-watch/api/driftWatch";
import { DriftEpisodeFilters } from "@/features/drift-watch/components/DriftEpisodeFilters";
import { DriftReviewRow } from "@/features/drift-watch/components/DriftReviewRow";
import { useDriftEpisodeFilters } from "@/features/drift-watch/hooks/useDriftEpisodeFilters";
import {
  filterAndSortEpisodes,
  inputFilterOptions,
} from "@/features/drift-watch/lib/driftEpisodeFilter";
import { episodeKey } from "@/features/drift-watch/lib/driftSeries";

const COLUMNS = [
  "First detected",
  "Channel",
  "Direction",
  "Offset",
  "Last 13 weeks",
  "Input status",
  "Review",
] as const;

const TH_CLASS = "pb-2 pr-4 text-xs font-semibold uppercase tracking-wide text-text-muted";

interface DriftEpisodesCardProps {
  readonly episodes: readonly DriftWatchEpisode[];
  readonly inputs: readonly DriftWatchInput[];
  readonly isLoading: boolean;
  readonly error: Error | null;
  /** episodeKey of the deep-linked / open episode. */
  readonly linkedKey: string | null;
  readonly onOpenEpisode: (episode: DriftWatchEpisode) => void;
}

/** "Episodes to review" card (ADR-088 D6): URL filters, ongoing first, one review row each. */
export function DriftEpisodesCard({
  episodes,
  inputs,
  isLoading,
  error,
  linkedKey,
  onOpenEpisode,
}: DriftEpisodesCardProps) {
  const filters = useDriftEpisodeFilters();
  const { show, inputId } = filters;
  const options = useMemo(() => inputFilterOptions(inputs, episodes), [inputs, episodes]);
  const rows = useMemo(
    () => filterAndSortEpisodes(episodes, { show, inputId, linkedKey }),
    [episodes, show, inputId, linkedKey],
  );
  const statusByInput = useMemo(
    () => new Map(inputs.map((input) => [input.input_id, input.status])),
    [inputs],
  );

  let body: ReactNode;
  if (error) {
    body = (
      <p role="alert" className="py-4 text-center text-sm text-sev-critical">
        Could not load episodes: {error.message}
      </p>
    );
  } else if (isLoading) {
    body = (
      <div className="space-y-3" data-testid="episodes-loading">
        <Skeleton className="h-10 w-full" />
        <Skeleton className="h-10 w-full" />
      </div>
    );
  } else if (episodes.length === 0) {
    body = (
      <p className="py-6 text-center text-sm text-text-muted" data-testid="episodes-empty-state">
        No drift episodes recorded yet.
      </p>
    );
  } else if (rows.length === 0) {
    // Only the default filter is on: say there is nothing ongoing (ADR-091 D3).
    const onlyDefault = show === "ongoing" && inputId == null;
    body = (
      <div className="flex flex-col items-center gap-2 py-6" data-testid="episodes-filter-empty">
        <p className="text-sm text-text-muted">
          {onlyDefault ? "No ongoing episodes." : "No episodes match the filter."}
        </p>
        <Button size="sm" variant="secondary" data-testid="filter-reset" onClick={filters.reset}>
          {onlyDefault ? "Show all episodes" : "Reset filters"}
        </Button>
      </div>
    );
  } else {
    body = (
      <div className="overflow-x-auto">
        <table className="w-full text-left" data-testid="episodes-table">
          <thead>
            <tr className="border-b border-border">
              {COLUMNS.map((column) => (
                <th key={column} className={TH_CLASS}>
                  {column}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((episode) => {
              const key = episodeKey(
                episode.input_id,
                episode.direction,
                episode.first_detected_ts,
              );
              return (
                <DriftReviewRow
                  key={`${key}|${episode.episode_id}`}
                  episode={episode}
                  inputStatus={
                    statusByInput.get(episode.input_id) ?? episode.input_status_at_detection
                  }
                  linked={key === linkedKey}
                  onOpen={onOpenEpisode}
                />
              );
            })}
          </tbody>
        </table>
      </div>
    );
  }

  return (
    <section
      data-testid="episodes-card"
      className="rounded-[var(--radius-card)] border border-border bg-bg-elevated p-4 shadow-[var(--shadow-elevation)]"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-text-muted">
          Episodes to review
        </h2>
        <DriftEpisodeFilters
          show={show}
          inputId={inputId}
          options={options}
          onShowChange={filters.setShow}
          onInputChange={filters.setInputId}
        />
      </div>
      {body}
    </section>
  );
}

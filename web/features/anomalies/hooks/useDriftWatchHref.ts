"use client";

import { useSearchParams } from "next/navigation";
import { useCallback } from "react";

import { buildDriftWatchHref } from "@/features/drift-watch/lib/driftWatchLink";
import { useScope } from "@/lib/useScope";

export interface DriftWatchEpisodeTarget {
  readonly inputId?: string | null;
  readonly episode?: string | null;
  readonly direction?: string | null;
}

/**
 * Builder for Drift Watch links in the current scope. Called with an
 * episode, the link opens that episode (see `buildDriftWatchHref`); called
 * with nothing, it opens the page for the scope. The shared dashboard params
 * of the current URL are carried along.
 */
export function useDriftWatchHref(): (target?: DriftWatchEpisodeTarget) => string {
  const search = useSearchParams();
  const { tenant, gh } = useScope();
  const searchString = search?.toString() ?? "";
  return useCallback(
    (target?: DriftWatchEpisodeTarget) =>
      buildDriftWatchHref({ tenant, gh, ...target }, new URLSearchParams(searchString)),
    [tenant, gh, searchString],
  );
}

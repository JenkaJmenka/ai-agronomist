"use client";

import { parseAsString, useQueryStates } from "nuqs";
import { useCallback } from "react";

import type { DriftWatchEpisode } from "@/features/drift-watch/api/driftWatch";
import { DRIFT_LINK_KEYS } from "@/features/drift-watch/lib/driftWatchLink";

const PANEL_PARSERS = {
  inputId: parseAsString,
  episode: parseAsString,
  direction: parseAsString,
};

export interface DriftPanelActions {
  readonly openEpisode: (episode: DriftWatchEpisode) => void;
  readonly openInput: (inputId: string) => void;
  readonly close: () => void;
}

/**
 * Opens and closes the Drift Watch panel through the deep-link URL keys
 * (ADR-088 D1): the open panel is the deep link, so a reload reopens it and a
 * copied URL points at the open episode. Only `input_id`, `episode` and
 * `direction` are written; every other key is left as it is.
 */
export function useDriftPanel(): DriftPanelActions {
  const [, setLink] = useQueryStates(PANEL_PARSERS, { urlKeys: DRIFT_LINK_KEYS });

  const openEpisode = useCallback(
    (episode: DriftWatchEpisode) => {
      void setLink({
        inputId: episode.input_id,
        episode: episode.first_detected_ts,
        direction: episode.direction,
      });
    },
    [setLink],
  );

  const openInput = useCallback(
    (inputId: string) => {
      void setLink({ inputId, episode: null, direction: null });
    },
    [setLink],
  );

  const close = useCallback(() => {
    void setLink({ inputId: null, episode: null, direction: null });
  }, [setLink]);

  return { openEpisode, openInput, close };
}

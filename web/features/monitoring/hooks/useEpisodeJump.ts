"use client";

import { parseAsString, useQueryStates } from "nuqs";
import { useCallback, useMemo } from "react";

import type { AnomalyBand } from "@/features/monitoring/lib/anomalyBands";
import { episodeBandFromParams } from "@/features/monitoring/lib/episodeJump";

export interface EpisodeJump {
  readonly episodeId: string | null;
  readonly from: string | null;
  readonly to: string | null;
  /** The episode span in unix seconds, or null when the URL keys are not valid. */
  readonly band: AnomalyBand | null;
  /** Removes the three episode keys in one update; no other key is touched. */
  readonly clear: () => void;
}

const EPISODE_PARSERS = {
  episodeId: parseAsString,
  episodeFrom: parseAsString,
  episodeTo: parseAsString,
};

/** Reads the episode a Monitoring jump carried in the URL (ADR-099 D1/D2). */
export function useEpisodeJump(): EpisodeJump {
  const [{ episodeId, episodeFrom, episodeTo }, setEpisode] = useQueryStates(EPISODE_PARSERS);
  const band = useMemo(
    () => episodeBandFromParams(episodeFrom, episodeTo),
    [episodeFrom, episodeTo],
  );
  const clear = useCallback(() => {
    void setEpisode({ episodeId: null, episodeFrom: null, episodeTo: null });
  }, [setEpisode]);
  return { episodeId, from: episodeFrom, to: episodeTo, band, clear };
}

"use client";

import { parseAsString, useQueryStates } from "nuqs";

import type { DriftWatchEpisode, DriftWatchInput } from "@/features/drift-watch/api/driftWatch";
import type { DriftPanelMode } from "@/features/drift-watch/components/DriftWatchPanel";
import {
  type DriftDeepLinkState,
  type DriftFocus,
  useDriftDeepLink,
} from "@/features/drift-watch/hooks/useDriftDeepLink";
import { episodeKey } from "@/features/drift-watch/lib/driftSeries";
import { DRIFT_LINK_KEYS, matchesLinkedEpisode } from "@/features/drift-watch/lib/driftWatchLink";

export interface DriftPanelTarget {
  readonly mode: DriftPanelMode;
  readonly episode: DriftWatchEpisode | null;
  readonly input: DriftWatchInput | null;
  readonly inputId: string;
  readonly focus: DriftFocus | null;
}

export interface DriftPanelTargetState {
  readonly deepLink: DriftDeepLinkState;
  /** What the panel shows; null when no panel is open. */
  readonly panel: DriftPanelTarget | null;
  /** episodeKey of the open / linked episode (row highlight). */
  readonly linkedKey: string | null;
  /** The URL's input_id when no episode is named (input mode). */
  readonly inputOnlyId: string | null;
}

function episodeTarget(
  episode: DriftWatchEpisode,
  inputs: readonly DriftWatchInput[],
): DriftPanelTarget {
  return {
    mode: "episode",
    episode,
    input: inputs.find((input) => input.input_id === episode.input_id) ?? null,
    inputId: episode.input_id,
    focus: {
      inputId: episode.input_id,
      episodeKey: episodeKey(episode.input_id, episode.direction, episode.first_detected_ts),
      episodeTs: episode.first_detected_ts,
    },
  };
}

/**
 * Decides which panel the Drift Watch page shows (ADR-088 D3). The URL keys
 * are the panel state: an episode found in the page's list opens at once;
 * else the deep-link lookup's match; a pending lookup shows a skeleton; an
 * input-only link opens input mode; a missing or failed lookup shows no panel.
 */
export function useDriftPanelTarget(
  tenant: string,
  gh: string,
  inputs: readonly DriftWatchInput[],
  episodes: readonly DriftWatchEpisode[],
): DriftPanelTargetState {
  const deepLink = useDriftDeepLink(tenant, gh);
  const [link] = useQueryStates(
    { inputId: parseAsString, episode: parseAsString, direction: parseAsString },
    { urlKeys: DRIFT_LINK_KEYS },
  );

  const listMatch = link.episode
    ? (episodes.find((ep) =>
        matchesLinkedEpisode(ep, {
          inputId: link.inputId,
          episode: link.episode ?? "",
          direction: link.direction,
        }),
      ) ?? null)
    : null;

  let panel: DriftPanelTarget | null = null;
  if (listMatch) {
    panel = episodeTarget(listMatch, inputs);
  } else if (deepLink.status === "found" && deepLink.episode) {
    panel = episodeTarget(deepLink.episode, inputs);
  } else if (deepLink.status === "loading" && link.episode) {
    panel = {
      mode: "loading",
      episode: null,
      input: null,
      inputId: link.inputId ?? "",
      focus: null,
    };
  } else if (deepLink.status === "found" && link.inputId) {
    panel = {
      mode: "input",
      episode: null,
      input: inputs.find((input) => input.input_id === link.inputId) ?? null,
      inputId: link.inputId,
      focus: null,
    };
  }

  const inputOnlyId = !link.episode && link.inputId ? link.inputId : null;
  const linkedKey =
    panel?.mode === "episode"
      ? (panel.focus?.episodeKey ?? null)
      : (deepLink.focus?.episodeKey ?? null);

  return { deepLink, panel, linkedKey, inputOnlyId };
}

"use client";

import type { DriftWatchEpisode, DriftWatchInput } from "@/features/drift-watch/api/driftWatch";
import type { DriftPanelTarget } from "@/features/drift-watch/hooks/driftPanelTypes";
import {
  type DriftDeepLinkState,
  useDriftDeepLink,
} from "@/features/drift-watch/hooks/useDriftDeepLink";
import { episodeKey } from "@/features/drift-watch/lib/driftSeries";
import { matchesLinkedEpisode } from "@/features/drift-watch/lib/driftWatchLink";

export interface DriftPanelTargetState {
  readonly deepLink: DriftDeepLinkState;
  /** What the panel shows; null when no panel is open. */
  readonly panel: DriftPanelTarget | null;
  /** True when the page's episode list holds the linked episode (ADR-089 D1). */
  readonly listMatched: boolean;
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
 * Decides which panel the Drift Watch page shows (ADR-088 D3, ADR-089 D1/D2).
 * The URL keys are the panel state: an episode found in the page's list opens
 * at once; else the deep-link lookup's match; a pending lookup shows a
 * skeleton; an input-only link opens input mode once the inputs list holds
 * that input; a missing or failed lookup, or an unknown input, shows no panel.
 */
export function useDriftPanelTarget(
  tenant: string,
  gh: string,
  inputs: readonly DriftWatchInput[],
  episodes: readonly DriftWatchEpisode[],
): DriftPanelTargetState {
  const deepLink = useDriftDeepLink(tenant, gh);
  const { link } = deepLink;

  const listMatch = link.episode
    ? (episodes.find((ep) =>
        matchesLinkedEpisode(ep, {
          inputId: link.inputId,
          episode: link.episode ?? "",
          direction: link.direction,
        }),
      ) ?? null)
    : null;

  // While the inputs list loads it is empty, so an input-only panel waits for it.
  const linkedInput = link.inputId
    ? (inputs.find((input) => input.input_id === link.inputId) ?? null)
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
  } else if (deepLink.status === "found" && linkedInput) {
    panel = {
      mode: "input",
      episode: null,
      input: linkedInput,
      inputId: linkedInput.input_id,
      focus: null,
    };
  }

  const inputOnlyId = !link.episode && link.inputId ? link.inputId : null;
  const linkedKey =
    panel?.mode === "episode"
      ? (panel.focus?.episodeKey ?? null)
      : (deepLink.focus?.episodeKey ?? null);

  return { deepLink, panel, listMatched: listMatch != null, linkedKey, inputOnlyId };
}

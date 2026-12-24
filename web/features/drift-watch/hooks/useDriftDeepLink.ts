"use client";

import { useQuery } from "@tanstack/react-query";
import { parseAsString, useQueryStates } from "nuqs";

import {
  type DriftWatchEpisode,
  fetchDriftWatchEpisodes,
} from "@/features/drift-watch/api/driftWatch";
import { episodeKey } from "@/features/drift-watch/lib/driftSeries";
import {
  DRIFT_LINK_KEYS,
  type DriftLinkedEpisodeRef,
  matchesLinkedEpisode,
} from "@/features/drift-watch/lib/driftWatchLink";
import { STALE_TIME_MS } from "@/lib/query";

/** What the page should open, highlight and scroll to. */
export interface DriftFocus {
  readonly inputId: string;
  /** `episodeKey(...)` of the linked episode; null when only an input is linked. */
  readonly episodeKey: string | null;
  /** `first_detected_ts` of the linked episode, used to place the chart window. */
  readonly episodeTs: string | null;
}

/** The parsed link keys (`input_id`, `episode`, `direction`) of the URL. */
export interface DriftLinkKeys {
  readonly inputId: string | null;
  readonly episode: string | null;
  readonly direction: string | null;
}

export type DriftDeepLinkState =
  | {
      readonly status: "none";
      readonly focus: null;
      readonly episode: null;
      readonly link: DriftLinkKeys;
    }
  | {
      readonly status: "loading";
      readonly focus: DriftFocus | null;
      readonly episode: null;
      readonly link: DriftLinkKeys;
    }
  | {
      readonly status: "found";
      readonly focus: DriftFocus;
      /** The matched episode; null for an input-only link. */
      readonly episode: DriftWatchEpisode | null;
      readonly link: DriftLinkKeys;
    }
  | {
      readonly status: "missing" | "error";
      readonly focus: DriftFocus | null;
      readonly episode: null;
      readonly link: DriftLinkKeys;
    };

/** Tolerance around the linked instant: the API filters on a range, not equality. */
const LOOKUP_SLACK_MS = 1000;

function toFocus(ep: DriftWatchEpisode): DriftFocus {
  return {
    inputId: ep.input_id,
    episodeKey: episodeKey(ep.input_id, ep.direction, ep.first_detected_ts),
    episodeTs: ep.first_detected_ts,
  };
}

/**
 * Reads the Drift Watch deep link (`input_id`, `episode`, `direction`; see
 * `buildDriftWatchHref`) and resolves the episode it names.
 *
 * The lookup is its own narrow query on `first_detected_ts` rather than a
 * search of the page's episode list, which holds only the newest 50: an
 * older episode must still be found, and "not in the list" must not be
 * reported as "no longer exists".
 */
export function useDriftDeepLink(tenant: string, gh: string): DriftDeepLinkState {
  const [link] = useQueryStates(
    {
      inputId: parseAsString,
      episode: parseAsString,
      direction: parseAsString,
    },
    { urlKeys: DRIFT_LINK_KEYS },
  );
  const keys: DriftLinkKeys = {
    inputId: link.inputId,
    episode: link.episode,
    direction: link.direction,
  };

  const episodeMs = link.episode ? Date.parse(link.episode) : Number.NaN;
  const hasEpisode = Number.isFinite(episodeMs);
  const ref: DriftLinkedEpisodeRef | null = hasEpisode
    ? { inputId: link.inputId, episode: link.episode ?? "", direction: link.direction }
    : null;

  const query = useQuery<DriftWatchEpisode[], Error>({
    queryKey: ["drift-watch", "linked-episode", tenant, gh, link.episode],
    queryFn: () =>
      fetchDriftWatchEpisodes({
        tenant,
        gh,
        since: new Date(episodeMs - LOOKUP_SLACK_MS).toISOString(),
        until: new Date(episodeMs + LOOKUP_SLACK_MS).toISOString(),
      }),
    staleTime: STALE_TIME_MS.anomaliesInWindow,
    enabled: hasEpisode,
  });

  const inputOnly: DriftFocus | null = link.inputId
    ? { inputId: link.inputId, episodeKey: null, episodeTs: null }
    : null;

  if (!ref) {
    // A link may name only an input, or carry an unparseable episode.
    if (link.episode) return { status: "missing", focus: inputOnly, episode: null, link: keys };
    return inputOnly
      ? { status: "found", focus: inputOnly, episode: null, link: keys }
      : { status: "none", focus: null, episode: null, link: keys };
  }
  if (query.isError) return { status: "error", focus: inputOnly, episode: null, link: keys };
  if (!query.data) return { status: "loading", focus: inputOnly, episode: null, link: keys };
  const match = query.data.find((ep) => matchesLinkedEpisode(ep, ref));
  return match
    ? { status: "found", focus: toFocus(match), episode: match, link: keys }
    : { status: "missing", focus: inputOnly, episode: null, link: keys };
}

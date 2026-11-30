import { pickDashboardSearchParams } from "@/lib/dashboardQuery";

/**
 * Deep-link query keys of the Drift Watch page. The backend builds the same
 * shape in `build_drift_watch_link` (src/api/services/anomaly_episode_service.py)
 * — keep the two in step.
 *
 * Scope travels as the app-wide `tenant` / `gh` keys (not `tenant_id` /
 * `greenhouse_id`): `useScope` and the greenhouse selector read those, so a
 * link to another greenhouse switches the whole shell.
 */
export const DRIFT_LINK_KEYS = {
  inputId: "input_id",
  episode: "episode",
  direction: "direction",
} as const;

export interface DriftWatchLinkTarget {
  readonly tenant: string;
  readonly gh: string;
  readonly inputId?: string | null;
  /** The episode's `first_detected_ts` (ISO-8601). */
  readonly episode?: string | null;
  /** `"+"` or `"-"`. Optional: an alert card does not know it. */
  readonly direction?: string | null;
}

/**
 * `/drift-watch?tenant=…&gh=…[&input_id=…&episode=…&direction=…]`.
 *
 * `carry` (usually the current URL's params) contributes the shared dashboard
 * keys (period, refresh, …) so the period survives the jump; the scope and
 * deep-link keys always come from `target`. `URLSearchParams` encodes `+` as
 * `%2B`, so neither a direction nor a `+00:00` offset turns into a space.
 */
export function buildDriftWatchHref(target: DriftWatchLinkTarget, carry?: URLSearchParams): string {
  const params = carry ? pickDashboardSearchParams(carry) : new URLSearchParams();
  params.set("tenant", target.tenant);
  params.set("gh", target.gh);
  if (target.inputId) params.set(DRIFT_LINK_KEYS.inputId, target.inputId);
  if (target.episode) params.set(DRIFT_LINK_KEYS.episode, target.episode);
  if (target.direction) params.set(DRIFT_LINK_KEYS.direction, target.direction);
  return `/drift-watch?${params.toString()}`;
}

export interface DriftLinkedEpisodeRef {
  readonly inputId: string | null;
  readonly episode: string;
  readonly direction: string | null;
}

/**
 * True when `ep` is the linked episode: same instant (compared as time, so
 * `Z` and `+00:00` spellings match), and same input / direction when the link
 * names them.
 */
export function matchesLinkedEpisode(
  ep: { readonly input_id: string; readonly direction: string; readonly first_detected_ts: string },
  ref: DriftLinkedEpisodeRef,
): boolean {
  const want = Date.parse(ref.episode);
  if (!Number.isFinite(want) || Date.parse(ep.first_detected_ts) !== want) return false;
  if (ref.inputId && ep.input_id !== ref.inputId) return false;
  if (ref.direction && ep.direction !== ref.direction) return false;
  return true;
}

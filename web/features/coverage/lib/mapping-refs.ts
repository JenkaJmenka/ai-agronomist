/**
 * Evidence refs (`ev1`, `ev2`, …) of an F2 proposal back to channel keys.
 *
 * The worker numbers the pack (src/api/services/llm/f2_evidence.py): first the
 * targets, sorted by key and capped at the item limit, then the context
 * channels (known role, status measured or suspect; exogenous_weather first,
 * then indoor_sensor, then the rest, by key within a role), capped likewise.
 *
 * Targets are exact: every target gets one proposal row, so the run's proposal
 * keys are the targets. Context is rebuilt from the current channel list,
 * without those targets (they were unclassified when the pack was built). A key
 * the run listed without a proposal was declared between the request and the
 * pack, so it may well be in the pack's context and is not excluded. Only a run
 * without proposals falls back to its channel list as targets (it shows no refs).
 * A ref that does not land on a channel resolves to null ("other channel").
 */

import type { SiteChannel } from "@/features/coverage/api/coverage";
import type { MappingRun } from "@/features/coverage/api/mapping";

/**
 * `LLM_MAX_SERIES_LEN` (default 8): the pack's item cap for targets and for context.
 * The API setting is env-configurable but not exposed; a changed value mis-resolves
 * refs past the cap until GET /runs returns the ref map itself (review F2-9 N2).
 */
export const PACK_ITEM_CAP = 8;

const CONTEXT_STATUSES = new Set(["measured", "suspect"]);
const CONTEXT_ROLE_ORDER: ReadonlyMap<string, number> = new Map([
  ["exogenous_weather", 0],
  ["indoor_sensor", 1],
]);

export interface ResolvedRef {
  readonly ref: string;
  /** Null when the ref cannot be resolved to a channel. */
  readonly channelKey: string | null;
}

/** Code-point order, as Python's `sorted` (not locale order). */
function byCodePoint(a: string, b: string): number {
  if (a === b) return 0;
  return a < b ? -1 : 1;
}

function targetKeys(run: Pick<MappingRun, "channel_keys" | "proposals">): string[] {
  const fromProposals = [...new Set(run.proposals.map((p) => p.channel_key))];
  const source = fromProposals.length > 0 ? fromProposals : [...new Set(run.channel_keys)];
  return source.sort(byCodePoint).slice(0, PACK_ITEM_CAP);
}

function contextKeys(channels: readonly SiteChannel[], exclude: ReadonlySet<string>): string[] {
  return channels
    .filter(
      (c) =>
        c.role !== "unclassified" && CONTEXT_STATUSES.has(c.status) && !exclude.has(c.channel_key),
    )
    .sort((a, b) => {
      const ra = CONTEXT_ROLE_ORDER.get(a.role) ?? 2;
      const rb = CONTEXT_ROLE_ORDER.get(b.role) ?? 2;
      return ra !== rb ? ra - rb : byCodePoint(a.channel_key, b.channel_key);
    })
    .slice(0, PACK_ITEM_CAP)
    .map((c) => c.channel_key);
}

/** Pack order of a run: index 0 is `ev1`. */
export function packKeys(
  run: Pick<MappingRun, "channel_keys" | "proposals">,
  channels: readonly SiteChannel[] | undefined,
): string[] {
  const targets = targetKeys(run);
  const exclude = new Set(run.proposals.length > 0 ? targets : [...run.channel_keys, ...targets]);
  return [...targets, ...contextKeys(channels ?? [], exclude)];
}

/** Resolves each distinct ref in order; non-string or malformed refs resolve to null. */
export function resolveEvidenceRefs(
  refs: readonly unknown[] | null | undefined,
  run: Pick<MappingRun, "channel_keys" | "proposals">,
  channels: readonly SiteChannel[] | undefined,
): ResolvedRef[] {
  const keys = packKeys(run, channels);
  const distinct = [...new Set((refs ?? []).map((raw) => String(raw)))];
  return distinct.map((ref) => {
    const match = /^ev([1-9][0-9]*)$/.exec(ref);
    const key = match ? keys[Number(match[1]) - 1] : undefined;
    return { ref, channelKey: key ?? null };
  });
}

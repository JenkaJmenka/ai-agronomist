/**
 * Evidence refs (`ev1`, `ev2`, …) of an F2 proposal back to channel keys.
 *
 * The API returns the ref map of each run (`evidence_ref_keys`, ADR-057 D2),
 * built from the pack the worker actually sent. The client only looks refs up
 * in it and never rebuilds the pack. A ref missing from the map, a malformed
 * ref, or any ref of a run without a map resolves to null ("other channel").
 */

import type { MappingRun } from "@/features/coverage/api/mapping";

export interface ResolvedRef {
  readonly ref: string;
  /** Null when the ref cannot be resolved to a channel. */
  readonly channelKey: string | null;
}

/**
 * Own-property lookup only: an inherited key such as `constructor` is not a ref.
 * A malformed ref is never a key of the API's map, so it resolves to null too.
 */
function lookup(map: Readonly<Record<string, string>> | null | undefined, ref: string) {
  return map && Object.hasOwn(map, ref) ? map[ref] : null;
}

/** Resolves each distinct ref in order through the run's `evidence_ref_keys`. */
export function resolveEvidenceRefs(
  refs: readonly unknown[] | null | undefined,
  run: Pick<MappingRun, "evidence_ref_keys">,
): ResolvedRef[] {
  const distinct = [...new Set((refs ?? []).map((raw) => String(raw)))];
  return distinct.map((ref) => ({ ref, channelKey: lookup(run.evidence_ref_keys, ref) }));
}

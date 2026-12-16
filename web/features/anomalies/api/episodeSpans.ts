/** Compact episode spans of the window (ADR-076 D1) — the payload the
 * episode overview (review-status bar and the three views) aggregates in the
 * client. Same episodes as /anomalies/episodes, without samples, not cached.
 */

import { z } from "zod";

import { type AnomalyWindowParams, windowQuery } from "@/features/anomalies/api/enriched";
import { EPISODE_VERDICT_VALUES } from "@/features/anomalies/api/episodes";

/**
 * Strict on `verdict`: an unknown value is a parse error, never folded into
 * "not reviewed" — a new verdict needs a deliberate client change.
 */
const episodeSpanSchema = z
  .object({
    episode_id: z.string(),
    record_id: z
      .string()
      .nullish()
      .transform((value) => value ?? null),
    channel: z.string(),
    detector: z.string(),
    start_ts: z.string(),
    end_ts: z.string(),
    verdict: z
      .enum(EPISODE_VERDICT_VALUES)
      .nullish()
      .transform((value) => value ?? null),
  })
  .loose();

export type EpisodeSpan = z.infer<typeof episodeSpanSchema>;

const episodeSpansResponseSchema = z
  .object({
    spans: z.array(episodeSpanSchema),
    span_count: z.number(),
    /** True when any source had more spans than the server bound and was cut. */
    truncated: z.boolean(),
    threshold: z.number(),
  })
  .loose();

export interface EpisodeSpansResult {
  readonly spans: EpisodeSpan[];
  readonly spanCount: number;
  readonly truncated: boolean;
  readonly threshold: number;
}

export async function fetchEpisodeSpans(
  params: AnomalyWindowParams & { signal?: AbortSignal },
): Promise<EpisodeSpansResult> {
  const query = windowQuery(params);
  const res = await fetch(`/api/bff/anomalies/episodes/spans?${query}`, {
    signal: params.signal,
  });
  if (!res.ok) {
    throw new Error(`Episode spans request failed (${res.status})`);
  }
  const body = episodeSpansResponseSchema.parse(await res.json());
  return {
    spans: body.spans,
    spanCount: body.span_count,
    truncated: body.truncated,
    threshold: body.threshold,
  };
}

/** Query-time anomaly episodes — contiguous flagged samples merged into events.
 *
 * The flat tables show one row per 5-minute sample, so a single continuous
 * event appears as N near-identical rows. This endpoint returns each event
 * once, with its span, extremum and trend direction.
 */

import { z } from "zod";

import { type AnomalyWindowParams, windowQuery } from "@/features/anomalies/api/enriched";

export const EPISODE_DIRECTIONS = ["drop", "spike"] as const;
export type EpisodeDirection = (typeof EPISODE_DIRECTIONS)[number];

export const EPISODE_TRENDS = ["worsening", "easing", "flat"] as const;
export type EpisodeTrend = (typeof EPISODE_TRENDS)[number];

export const EPISODE_MOVEMENTS = ["rising", "falling", "steady"] as const;
export type EpisodeMovement = (typeof EPISODE_MOVEMENTS)[number];

/**
 * Operator Feedback verdict of an episode (ADR-077 D2/D3). Defined here, not
 * imported from features/feedback, so the anomalies feature owns its contract.
 */
export const EPISODE_VERDICT_VALUES = ["confirmed_anomaly", "false_positive", "unclear"] as const;
export type EpisodeVerdictValue = (typeof EPISODE_VERDICT_VALUES)[number];

/**
 * Mirrors ANOMALY_EPISODE_MAX in src/config.py (default 200). The backend
 * ranks episodes by peak_score and caps the returned list at this many —
 * episode_count already reflects the capped length, so an episode list at
 * exactly this length is the only client-side signal that more episodes
 * exist in the window than are shown.
 */
export const ANOMALY_EPISODE_MAX = 200;

const episodeSampleSchema = z.object({
  timestamp: z.string(),
  anomaly_score: z.number().nullable().optional(),
  affected_sensors: z.array(z.string()).default([]),
  reasoning: z.string().nullable().optional(),
  values: z.record(z.string(), z.number()).default({}),
  detected_severity: z.string().nullable().optional(),
});

const episodeSchema = z.object({
  episode_id: z.string(),
  channel: z.string(),
  detector: z.string(),
  direction: z.enum(EPISODE_DIRECTIONS).nullable(),
  start_ts: z.string(),
  end_ts: z.string(),
  duration_seconds: z.number().nullable(),
  sample_count: z.number(),
  peak_score: z.number(),
  peak_ts: z.string(),
  severity: z.string(),
  first_value: z.number().nullable(),
  last_value: z.number().nullable(),
  /** The extremum reached during the episode — min for a drop, max for a spike. */
  peak_value: z.number().nullable(),
  /** Band-relative severity direction; "flat" whenever `direction` is null. */
  trend: z.enum(EPISODE_TRENDS),
  /** Which way the value actually moved — available on every channel. */
  movement: z.enum(EPISODE_MOVEMENTS).default("steady"),
  slope_per_hour: z.number().nullable(),
  affected_sensors: z.array(z.string()).default([]),
  headline: z.string(),
  /** True when the queried window clipped the episode — duration is a lower bound. */
  is_truncated_start: z.boolean(),
  is_truncated_end: z.boolean(),
  samples: z.array(episodeSampleSchema).default([]),
  /**
   * Stuck-fault-only; null for every other detector and for a stuck fault
   * with no matching `anomaly_episodes` row. `.nullish()` (not `.nullable()`)
   * because a response served from the 300s query-result cache
   * (REDIS_CACHE_EXPIRE_SECONDS) can predate this field and omit the key
   * entirely — the transform folds that absence into the same `null` an
   * explicit server-sent null produces, so callers only ever see
   * `number | null`, never `undefined`.
   */
  frozen_sample_count: z
    .number()
    .nullish()
    .transform((value) => value ?? null),
  /** Stuck-fault-only; expected readings at the channel's pinned cadence across the freeze, not a row tally. Same cache-staleness reasoning as frozen_sample_count. */
  raw_slot_count: z
    .number()
    .nullish()
    .transform((value) => value ?? null),
  /**
   * Drift-watch-only (ADR-013 §4/§5); null for every other detector. `.nullish()`
   * for the same cache-staleness reason as frozen_sample_count. zod strips
   * unknown keys, so these must be declared or the card never sees them.
   */
  drift_offset: z
    .number()
    .nullish()
    .transform((value) => value ?? null)
    .optional(),
  drift_input_id: z
    .string()
    .nullish()
    .transform((value) => value ?? null)
    .optional(),
  drift_first_detected_ts: z
    .string()
    .nullish()
    .transform((value) => value ?? null)
    .optional(),
  drift_input_kind: z
    .enum(["paired_probes", "virtual_sensor", "physics"])
    .nullish()
    .transform((value) => value ?? null)
    .optional(),
  /** Backend-built operator wording; rendered as given, never recomposed. */
  drift_message: z
    .string()
    .nullish()
    .transform((value) => value ?? null)
    .optional(),
  /**
   * ADR-018 explanation summary. All absent when the episode has no
   * explanation row (or the response predates the fields) — the row then
   * renders no explanation line.
   */
  record_id: z.string().nullish().optional(),
  explanation_status: z.enum(["pending", "explained", "unknown", "failed"]).nullish().optional(),
  likely_cause_label: z.string().nullish().optional(),
  explanation_confidence: z.enum(["low", "medium", "high"]).nullish().optional(),
  /**
   * ADR-077 D2 verdict of the linked `anomaly_episodes` row; null when none.
   * `.nullish()` for the same 300s cache-staleness reason as frozen_sample_count;
   * a missing key parses to null.
   */
  verdict: z
    .enum(EPISODE_VERDICT_VALUES)
    .nullish()
    .transform((value) => value ?? null),
});

/**
 * The parser always sets `verdict` (null when absent); the type keeps the key
 * optional so episode objects built before the field existed stay valid.
 */
export type AnomalyEpisode = Omit<z.infer<typeof episodeSchema>, "verdict"> & {
  verdict?: EpisodeVerdictValue | null;
};
export type AnomalyEpisodeSample = z.infer<typeof episodeSampleSchema>;

/**
 * A drift-information item from the /anomalies/episodes response (ADR-013 §6).
 *
 * These are NOT alerts: they are informational records of drift detected on
 * inputs whose alert gate is off, in shadow mode, or otherwise ineligible.
 * They must never be counted in anomaly_count / episode_count or affect any
 * alert badge.
 */
const driftInfoItemSchema = z
  .object({
    kind: z.literal("drift_info"),
    input_id: z.string(),
    input_name: z.string(),
    target_channel: z.string(),
    direction: z.enum(["+", "-"]),
    first_detected_ts: z.string(),
    last_confirmed_ts: z.string(),
    ongoing: z.boolean(),
    offset_robust: z.number().nullable(),
    input_status: z.enum(["armed", "shadow"]),
    alert_state: z.enum(["off", "eligible", "suspended"]),
    alert_state_reason: z.string().nullable(),
    label: z.enum(["confirmed_drift", "false_alarm"]).nullable(),
    drift_watch_link: z.string(),
  })
  .loose();

export type DriftInfoItem = z.infer<typeof driftInfoItemSchema>;

const episodesResponseSchema = z
  .object({
    episodes: z.array(episodeSchema),
    episode_count: z.number(),
    anomaly_count: z.number(),
    /**
     * Drift info items whose alert gate is off. Optional with an empty-array
     * default so the field is absent on responses from API versions that
     * predate commit 5567274.
     */
    drift_info_items: z.array(driftInfoItemSchema).optional().default([]),
  })
  .loose();

export interface AnomalyEpisodesResult {
  readonly episodes: AnomalyEpisode[];
  readonly episodeCount: number;
  /** Full-window flagged row count — the samples these episodes merge. */
  readonly anomalyCount: number;
  /** Drift info items — informational only, never counted in anomalyCount. */
  readonly driftInfoItems: DriftInfoItem[];
}

export async function fetchAnomalyEpisodes(
  params: AnomalyWindowParams & { signal?: AbortSignal },
): Promise<AnomalyEpisodesResult> {
  const query = windowQuery(params);
  const res = await fetch(`/api/bff/anomalies/episodes?${query}`, {
    signal: params.signal,
  });
  if (!res.ok) {
    throw new Error(`Anomaly episodes request failed (${res.status})`);
  }
  const body = episodesResponseSchema.parse(await res.json());
  return {
    episodes: body.episodes,
    episodeCount: body.episode_count,
    anomalyCount: body.anomaly_count,
    driftInfoItems: body.drift_info_items,
  };
}

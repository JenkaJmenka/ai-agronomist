/** Drift watch data access via the BFF. */

import { z } from "zod";

export const driftWatchInputSchema = z
  .object({
    input_id: z.string(),
    kind: z.string(),
    target_channel: z.string(),
    status: z.string(),
    status_reason: z.string(),
    calibrated_at: z.string().nullable().optional(),
    updated_at: z.string(),
    false_alarm_rate: z.number().nullable().optional(),
    detection_rate: z.number().nullable().optional(),
    greenhouse_id: z.string().optional(),
    alert_state: z.string().optional(),
    alert_state_reason: z.string().nullable().optional(),
    oos_count: z.number().nullable().optional(),
    raw_count: z.number().nullable().optional(),
    budget: z.number().optional(),
  })
  .loose();

export type DriftWatchInput = z.infer<typeof driftWatchInputSchema>;

export const driftWatchEpisodeSchema = z
  .object({
    input_id: z.string(),
    episode_id: z.string(),
    target_channel: z.string(),
    direction: z.string(),
    first_detected_ts: z.string(),
    last_confirmed_ts: z.string(),
    onset_estimate_ts: z.string().nullable().optional(),
    offset_estimate: z.number().nullable().optional(),
    peak_statistic: z.number().nullable().optional(),
    input_status_at_detection: z.string(),
    ongoing: z.boolean(),
    armed: z.boolean(),
    offset_robust: z.number().nullable().optional(),
    suppressed_by: z.string().nullable().optional(),
    label: z.string().nullable().optional(),
    alert_message: z.string().nullable().optional(),
  })
  .loose();

export type DriftWatchEpisode = z.infer<typeof driftWatchEpisodeSchema>;

const inputListSchema = z.array(driftWatchInputSchema);
const episodeListSchema = z.array(driftWatchEpisodeSchema);

export async function fetchDriftWatchInputs(params: {
  tenant: string;
  gh: string;
}): Promise<DriftWatchInput[]> {
  const query = new URLSearchParams({
    tenant_id: params.tenant,
    greenhouse_id: params.gh,
  });
  const res = await fetch(`/api/bff/drift-watch/inputs?${query}`);
  if (!res.ok) {
    throw new Error(`Drift watch inputs request failed (${res.status})`);
  }
  return inputListSchema.parse(await res.json());
}

export const DRIFT_EPISODE_LIST_LIMIT = 50;

export async function fetchDriftWatchEpisodes(params: {
  tenant: string;
  gh: string;
  limit?: number;
  /** Inclusive bounds on `first_detected_ts` (ISO-8601). */
  since?: string;
  until?: string;
}): Promise<DriftWatchEpisode[]> {
  const query = new URLSearchParams({
    tenant_id: params.tenant,
    greenhouse_id: params.gh,
    limit: String(params.limit ?? DRIFT_EPISODE_LIST_LIMIT),
  });
  if (params.since) query.set("since", params.since);
  if (params.until) query.set("until", params.until);
  const res = await fetch(`/api/bff/drift-watch/episodes?${query}`);
  if (!res.ok) {
    throw new Error(`Drift watch episodes request failed (${res.status})`);
  }
  return episodeListSchema.parse(await res.json());
}

export type DriftWatchLabel = "confirmed_drift" | "false_alarm";

/** Natural key of an episode plus the operator's label (matches DriftWatchFeedbackRequest). */
export interface DriftWatchFeedbackInput {
  readonly tenant_id: string;
  readonly greenhouse_id: string;
  readonly input_id: string;
  readonly direction: "+" | "-";
  readonly first_detected_ts: string;
  readonly label: DriftWatchLabel;
  readonly note?: string;
  readonly created_by?: string;
}

export async function postDriftWatchFeedback(body: DriftWatchFeedbackInput): Promise<void> {
  const res = await fetch("/api/bff/drift-watch/feedback", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    throw new Error(`Drift watch feedback request failed (${res.status})`);
  }
}

export type DriftWatchClearInput = Omit<DriftWatchFeedbackInput, "label" | "note" | "created_by">;

/** Remove an episode label. 404 means it is already gone, which is the state we wanted. */
export async function deleteDriftWatchFeedback(key: DriftWatchClearInput): Promise<void> {
  const params = new URLSearchParams({
    tenant_id: key.tenant_id,
    greenhouse_id: key.greenhouse_id,
    input_id: key.input_id,
    direction: key.direction,
    first_detected_ts: key.first_detected_ts,
  });
  const res = await fetch(`/api/bff/drift-watch/feedback?${params.toString()}`, {
    method: "DELETE",
  });
  if (!res.ok && res.status !== 404) {
    throw new Error(`Drift watch clear label request failed (${res.status})`);
  }
}

export const driftSeriesPointSchema = z
  .object({
    ts: z.string(),
    target: z.number().nullable().optional(),
    reference: z.number().nullable().optional(),
    residual: z.number().nullable().optional(),
    dev: z.number().nullable().optional(),
    s_pos: z.number().nullable().optional(),
    s_neg: z.number().nullable().optional(),
    alarm_dir: z.string().nullable().optional(),
  })
  .loose();

export const driftSeriesEpisodeSchema = z
  .object({
    first_detected_ts: z.string(),
    onset_ts: z.string().nullable().optional(),
    last_confirmed_ts: z.string().nullable().optional(),
    direction: z.string(),
    offset_robust: z.number().nullable().optional(),
    label: z.string().nullable().optional(),
    suppressed_by: z.string().nullable().optional(),
  })
  .loose();

export const driftReplayOnsetSchema = z
  .object({
    ts: z.string(),
    direction: z.enum(["+", "-"]),
    reason: z.enum(["episode", "in_sample", "unmatched"]),
  })
  .loose();

export type DriftReplayOnset = z.infer<typeof driftReplayOnsetSchema>;

export const driftSeriesSchema = z
  .object({
    input_id: z.string(),
    kind: z.string(),
    target_channel: z.string(),
    unit: z.string(),
    status: z.string(),
    alert_state: z.string(),
    calibration_window_end: z.string().nullable().optional(),
    min_shift: z.number(),
    alert_floor: z.number(),
    h: z.number().nullable().optional(),
    sigma: z.number().nullable().optional(),
    window_start: z.string(),
    window_end: z.string(),
    points: z.array(driftSeriesPointSchema),
    episodes: z.array(driftSeriesEpisodeSchema),
    replay_mismatch: z.number(),
    reason: z.string().nullable().optional(),
    replay_onsets: z.array(driftReplayOnsetSchema).optional(),
  })
  .loose();

export type DriftSeries = z.infer<typeof driftSeriesSchema>;
export type DriftSeriesPoint = z.infer<typeof driftSeriesPointSchema>;
export type DriftSeriesEpisode = z.infer<typeof driftSeriesEpisodeSchema>;

const MS_PER_WEEK = 7 * 24 * 3600 * 1000;

/** Weeks the backend returns when no start/end is sent (`_SERIES_DEFAULT_WEEKS`). */
const SERVER_DEFAULT_WEEKS = 13;

async function getSeries(path: string, query?: URLSearchParams): Promise<DriftSeries> {
  const url = `/api/bff/drift-watch/inputs/${path}/series${query ? `?${query}` : ""}`;
  const res = await fetch(url);
  if (!res.ok) {
    throw new Error(`Drift watch series request failed (${res.status})`);
  }
  return driftSeriesSchema.parse(await res.json());
}

/**
 * Explicit window for a series request, or `null` for the server default.
 *
 * The window is the last `weeks` weeks up to `anchorEndMs`. When `focusMs`
 * (a deep-linked episode) falls outside it, the window is centred on the
 * focus instead, clamped so it never runs past the anchor.
 */
export function seriesWindow(
  anchorEndMs: number,
  weeks: number,
  focusMs?: number | null,
): { readonly startMs: number; readonly endMs: number } | null {
  const span = weeks * MS_PER_WEEK;
  let endMs = anchorEndMs;
  let startMs = endMs - span;
  const focus = focusMs ?? Number.NaN;
  const shifted = Number.isFinite(focus) && (focus < startMs || focus > endMs);
  if (shifted) {
    endMs = Math.min(anchorEndMs, focus + span / 2);
    startMs = endMs - span;
  }
  if (!shifted && weeks === SERVER_DEFAULT_WEEKS) return null;
  return { startMs, endMs };
}

/**
 * Replayed series for one input over the last `weeks` weeks of its data.
 *
 * The window is anchored on the input's last processed timestamp, which the
 * server owns. It must never be anchored on the browser clock: data that ends
 * before or after "now" (replayed or backfilled uploads) would be plotted
 * against a window that does not contain it. The default window is therefore
 * requested without start/end; longer windows (or a window centred on a
 * deep-linked `focusTs`, see `seriesWindow`) read the anchor from that
 * response's `window_end` and then ask for the explicit range.
 */
export async function fetchDriftWatchSeries(params: {
  tenant: string;
  gh: string;
  inputId: string;
  weeks: number;
  focusTs?: string | null;
}): Promise<DriftSeries> {
  const path = [params.tenant, params.gh, params.inputId].map(encodeURIComponent).join("/");
  const anchored = await getSeries(path);
  if (anchored.reason) return anchored;
  const focusMs = params.focusTs ? Date.parse(params.focusTs) : null;
  const win = seriesWindow(Date.parse(anchored.window_end), params.weeks, focusMs);
  if (!win) return anchored;
  return getSeries(
    path,
    new URLSearchParams({
      start: new Date(win.startMs).toISOString(),
      end: new Date(win.endMs).toISOString(),
    }),
  );
}

/**
 * Replayed series for one input over an explicit range: ONE request with `start` and `end` as
 * ISO strings (ADR-117 L1). The caller owns the range; it is never read from the browser clock.
 */
export async function fetchDriftWatchSeriesRange(params: {
  tenant: string;
  gh: string;
  inputId: string;
  startMs: number;
  endMs: number;
}): Promise<DriftSeries> {
  const path = [params.tenant, params.gh, params.inputId].map(encodeURIComponent).join("/");
  return getSeries(
    path,
    new URLSearchParams({
      start: new Date(params.startMs).toISOString(),
      end: new Date(params.endMs).toISOString(),
    }),
  );
}

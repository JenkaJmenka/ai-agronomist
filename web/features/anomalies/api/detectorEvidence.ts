/**
 * The numbers a site detector stored for one persisted episode, and its difference series,
 * via the BFF (ADR-099 D3, D5). Parsed by shape only: no detector id, no channel name.
 */

import { z } from "zod";

/** A nullable number from the server; a missing value is folded to null. */
const num = z
  .number()
  .nullish()
  .transform((value) => value ?? null);

/** A nullable string from the server; a missing value is folded to null. */
const str = z
  .string()
  .nullish()
  .transform((value) => value ?? null);

const pairEvidenceSchema = z
  .object({
    residual_mean: num,
    clean_band_median: num,
    clean_band_scale: num,
    share_beyond_k: num,
    k: num,
    window_minutes: num,
    regime: str,
    season: str,
    calibration: str,
  })
  .loose();

export type PairEvidence = z.infer<typeof pairEvidenceSchema>;

const factValueSchema = z.union([z.boolean(), z.number(), z.string(), z.null()]);

export type FactValue = z.infer<typeof factValueSchema>;

const detectorEvidenceSchema = z
  .object({
    episode_id: z.string(),
    available: z.boolean(),
    reason: str,
    detector_id: str,
    binding_key: str,
    mode: str,
    channels: z
      .array(z.string())
      .nullish()
      .transform((value) => value ?? []),
    onset_ts: str,
    detected_ts: str,
    end_ts: str,
    is_ongoing: z
      .boolean()
      .nullish()
      .transform((value) => value ?? null),
    duration_hours: num,
    sample_count: num,
    pair: pairEvidenceSchema.nullish().transform((value) => value ?? null),
    facts: z
      .record(z.string(), factValueSchema)
      .nullish()
      .transform((value) => value ?? {}),
    residual_description: str,
    has_difference_view: z
      .boolean()
      .nullish()
      .transform((value) => value ?? false),
  })
  .loose();

export type DetectorEvidence = z.infer<typeof detectorEvidenceSchema>;

const detectorSeriesPointSchema = z
  .object({
    ts: z.string(),
    residual: num,
    centre: num,
    lower: num,
    upper: num,
  })
  .loose();

export type DetectorSeriesPoint = z.infer<typeof detectorSeriesPointSchema>;

const detectorSeriesSchema = z
  .object({
    episode_id: z.string(),
    available: z.boolean(),
    reason: str,
    detector_id: str,
    channels: z
      .array(z.string())
      .nullish()
      .transform((value) => value ?? []),
    residual_description: str,
    k: num,
    onset_ts: str,
    detected_ts: str,
    end_ts: str,
    is_ongoing: z
      .boolean()
      .nullish()
      .transform((value) => value ?? null),
    window_start: str,
    window_end: str,
    window_clamped: z
      .boolean()
      .nullish()
      .transform((value) => value ?? false),
    downsampled: z
      .boolean()
      .nullish()
      .transform((value) => value ?? false),
    band_source: str,
    calibrated_to: str,
    points: z
      .array(detectorSeriesPointSchema)
      .nullish()
      .transform((value) => value ?? []),
  })
  .loose();

export type DetectorSeries = z.infer<typeof detectorSeriesSchema>;

interface Scope {
  readonly tenant: string;
  readonly gh: string;
}

interface SeriesScope extends Scope {
  readonly start?: string | null;
  readonly end?: string | null;
}

function episodeUrl(recordId: string, suffix: string, query: URLSearchParams): string {
  return `/api/bff/anomalies/episodes/${encodeURIComponent(recordId)}/${suffix}?${query}`;
}

async function getOrNull<T>(url: string, schema: z.ZodType<T>, what: string, signal?: AbortSignal) {
  const res = await fetch(url, { signal });
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(`${what} failed (${res.status})`);
  return schema.parse(await res.json());
}

/** The stored evidence of one persisted episode; null when the episode is unknown (404). */
export async function fetchDetectorEvidence(
  recordId: string,
  scope: Scope,
  signal?: AbortSignal,
): Promise<DetectorEvidence | null> {
  const query = new URLSearchParams({ tenant_id: scope.tenant, greenhouse_id: scope.gh });
  return getOrNull(
    episodeUrl(recordId, "detector-evidence", query),
    detectorEvidenceSchema,
    "Detector evidence",
    signal,
  );
}

/**
 * The difference series of one persisted episode; null when the episode is unknown (404).
 * `start` and `end` are sent only together: the server refuses one without the other.
 */
export async function fetchDetectorSeries(
  recordId: string,
  scope: SeriesScope,
  signal?: AbortSignal,
): Promise<DetectorSeries | null> {
  const query = new URLSearchParams({ tenant_id: scope.tenant, greenhouse_id: scope.gh });
  if (scope.start && scope.end) {
    query.set("start", scope.start);
    query.set("end", scope.end);
  }
  return getOrNull(
    episodeUrl(recordId, "detector-series", query),
    detectorSeriesSchema,
    "Detector series",
    signal,
  );
}

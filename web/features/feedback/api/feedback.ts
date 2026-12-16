/** Operator feedback data access via the BFF (plan §8 P5). */

import { z } from "zod";

export const REVIEW_ITEM_KINDS = ["incident", "episode"] as const;
export type ReviewItemKind = (typeof REVIEW_ITEM_KINDS)[number];

const reviewItemSchema = z
  .object({
    kind: z.enum(REVIEW_ITEM_KINDS),
    id: z.string(),
    tenant_id: z.string(),
    greenhouse_id: z.string(),
    detected_at: z.string(),
    end_ts: z.string().nullish(),
    anomaly_score: z.number().nullish(),
    fault_type: z.string().nullish(),
    root_cause: z.string().nullish(),
    root_cause_details: z
      .object({
        pattern_type: z.string().nullable().optional(),
        affected_sensors: z.array(z.string()).optional(),
        hint_summary: z.string().nullable().optional(),
        reasoning: z.string().nullable().optional(),
      })
      .loose()
      .nullish(),
    channel: z.string().nullish(),
    detector: z.string().nullish(),
    severity: z.string().nullish(),
    is_ongoing: z.boolean().nullish(),
    explanation_status: z.enum(["pending", "explained", "unknown", "failed"]).nullish(),
    likely_cause_label: z.string().nullish(),
    // ExplanationLine renders only these three; an unexpected value shows no chip.
    explanation_confidence: z.enum(["low", "medium", "high"]).nullish().catch(null),
  })
  .loose();

export type ReviewQueueItem = z.infer<typeof reviewItemSchema>;

const reviewQueueSchema = z
  .object({
    items: z.array(reviewItemSchema),
    open_count: z.number(),
  })
  .loose();

export type ReviewQueue = z.infer<typeof reviewQueueSchema>;

/** Open incidents (live) and open upload episodes in one list (ADR-040 §2.5). */
export async function fetchReviewQueue(params: {
  tenant: string;
  gh: string;
}): Promise<ReviewQueue> {
  const query = new URLSearchParams({
    tenant_id: params.tenant,
    greenhouse_id: params.gh,
  });
  const res = await fetch(`/api/bff/feedback/review-queue?${query}`);
  if (!res.ok) {
    throw new Error(`Review queue request failed (${res.status})`);
  }
  return reviewQueueSchema.parse(await res.json());
}

/** Operator verdicts (ADR-076 D3). Incidents accept only the first two. */
export const EPISODE_VERDICTS = ["confirmed_anomaly", "false_positive", "unclear"] as const;
export type EpisodeVerdict = (typeof EPISODE_VERDICTS)[number];

export interface VerdictInput {
  readonly tenant: string;
  readonly kind: ReviewItemKind;
  readonly itemId: string;
  readonly verdict: EpisodeVerdict;
  readonly operatorId: string;
  readonly confidence: number;
  readonly patternObserved?: string;
  readonly actualRootCause?: string;
}

const verdictResponseSchema = z
  .object({
    status: z.string(),
    incident_id: z.string(),
    learning_triggered: z.boolean(),
    progress_to_retrain: z.string(),
  })
  .loose();

export type VerdictResponse = z.infer<typeof verdictResponseSchema>;

/** POST the operator verdict — body field names follow the API contract
 *  (customer_id is the documented legacy name for tenant, see G9). */
export async function submitVerdict(input: VerdictInput): Promise<VerdictResponse> {
  if (input.verdict === "unclear") {
    // mark-anomaly stores a boolean only; incidents have no third value.
    throw new Error("Incidents accept only a true anomaly or a false positive verdict");
  }
  const res = await fetch("/api/bff/feedback/mark-anomaly", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({
      customer_id: input.tenant,
      incident_id: input.itemId,
      is_true_anomaly: input.verdict === "confirmed_anomaly",
      operator_id: input.operatorId,
      operator_confidence: input.confidence,
      pattern_type_observed: input.patternObserved || null,
      actual_root_cause: input.actualRootCause || null,
    }),
  });
  if (!res.ok) {
    const detail = await res
      .json()
      .then((body: { detail?: unknown }) => body.detail)
      .catch(() => undefined);
    throw new Error(typeof detail === "string" ? detail : `Verdict failed (${res.status})`);
  }
  return verdictResponseSchema.parse(await res.json());
}

const episodeVerdictResponseSchema = z
  .object({
    status: z.string(),
    episode_id: z.string(),
    verdict: z.enum(EPISODE_VERDICTS),
    learning_triggered: z.boolean(),
  })
  .loose();

export type EpisodeVerdictResponse = z.infer<typeof episodeVerdictResponseSchema>;

/** POST an upload-episode verdict as the `verdict` field, which carries
 *  'unclear' too (ADR-076 D3); the legacy boolean field is never sent.
 *  Stored as a label only: it never reaches
 *  the learner or the retrain counter (ADR-040 §2.6). */
export async function submitEpisodeVerdict(input: VerdictInput): Promise<EpisodeVerdictResponse> {
  const res = await fetch("/api/bff/feedback/episode-verdict", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({
      tenant_id: input.tenant,
      episode_id: input.itemId,
      verdict: input.verdict,
      operator_id: input.operatorId,
      operator_confidence: input.confidence,
      pattern_type_observed: input.patternObserved || null,
      actual_root_cause: input.actualRootCause || null,
    }),
  });
  if (!res.ok) {
    const detail = await res
      .json()
      .then((body: { detail?: unknown }) => body.detail)
      .catch(() => undefined);
    throw new Error(typeof detail === "string" ? detail : `Verdict failed (${res.status})`);
  }
  return episodeVerdictResponseSchema.parse(await res.json());
}

const learningProgressSchema = z
  .object({
    progress_percent: z.number().optional(),
    samples_needed: z.number().optional(),
    high_quality_count: z.number().optional(),
    total_feedback: z.number().optional(),
    last_retrain: z.string().nullable().optional(),
  })
  .loose();

export type LearningProgress = z.infer<typeof learningProgressSchema>;

export async function fetchLearningProgress(tenant: string): Promise<LearningProgress> {
  const res = await fetch(`/api/bff/feedback/learning-progress/${encodeURIComponent(tenant)}`);
  if (!res.ok) {
    throw new Error(`Learning progress request failed (${res.status})`);
  }
  return learningProgressSchema.parse(await res.json());
}

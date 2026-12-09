/** Episode explanation detail (ADR-018 §7.2): GET /anomalies/episodes/{record_id}/explanation. */

import { z } from "zod";

export const EXPLANATION_STATUSES = ["pending", "explained", "unknown", "failed"] as const;
export type ExplanationStatus = (typeof EXPLANATION_STATUSES)[number];

export const EXPLANATION_CONFIDENCES = ["low", "medium", "high"] as const;
export type ExplanationConfidence = (typeof EXPLANATION_CONFIDENCES)[number];

const hypothesisSchema = z
  .object({
    code: z.string().nullish(),
    label: z.string(),
    confidence: z.enum(EXPLANATION_CONFIDENCES).nullish(),
    supports: z.array(z.string()).default([]),
    contradicts: z.array(z.string()).default([]),
  })
  .loose();

const missingDataSchema = z
  .object({
    what: z.string(),
    why: z.string().nullish(),
  })
  .loose();

const checkSchema = z
  .object({
    step: z.string(),
    kind: z.string().nullish(),
  })
  .loose();

/** The stored F1 answer (ADR-018 §5.1). Every list defaults to empty. */
const resultSchema = z
  .object({
    hypotheses: z.array(hypothesisSchema).default([]),
    missing_data: z.array(missingDataSchema).default([]),
    checks: z.array(checkSchema).default([]),
    unknown_reason: z.string().nullish(),
  })
  .loose();

const explanationSchema = z
  .object({
    episode_id: z.string(),
    status: z.enum(EXPLANATION_STATUSES),
    likely_cause_label: z.string().nullish(),
    confidence: z.enum(EXPLANATION_CONFIDENCES).nullish(),
    result: resultSchema.nullish(),
    evidence: z.record(z.string(), z.unknown()).nullish(),
    unknown_reason: z.string().nullish(),
    error: z.string().nullish(),
    provider: z.string().nullish(),
    model: z.string().nullish(),
  })
  .loose();

export type EpisodeExplanation = z.infer<typeof explanationSchema>;
export type ExplanationHypothesis = z.infer<typeof hypothesisSchema>;
export type ExplanationMissingData = z.infer<typeof missingDataSchema>;
export type ExplanationCheck = z.infer<typeof checkSchema>;

/** A non-2xx (non-404) answer from the explanation endpoint. */
export class ExplanationHttpError extends Error {
  readonly status: number;

  constructor(status: number) {
    super(`Episode explanation request failed (${status})`);
    this.name = "ExplanationHttpError";
    this.status = status;
  }
}

export async function fetchEpisodeExplanation(
  recordId: string,
  scope: { tenant: string; gh: string },
  signal?: AbortSignal,
): Promise<EpisodeExplanation | null> {
  const query = new URLSearchParams({ tenant_id: scope.tenant, greenhouse_id: scope.gh });
  const res = await fetch(
    `/api/bff/anomalies/episodes/${encodeURIComponent(recordId)}/explanation?${query}`,
    { signal },
  );
  if (res.status === 404) return null;
  if (!res.ok) {
    throw new ExplanationHttpError(res.status);
  }
  return explanationSchema.parse(await res.json());
}

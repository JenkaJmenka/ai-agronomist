/** AI review of one alert card and its repeat facts, via the BFF (ADR-085 §4, §5, §6). */

import { z } from "zod";

/** The fixed label every AI review carries (ADR-085 D8). */
export const AI_REVIEW_LABEL = "AI review, not a human agronomist";

export const AI_REVIEW_VERDICTS = ["plausible_fault", "likely_false_alarm", "cannot_tell"] as const;
export type AiReviewVerdict = (typeof AI_REVIEW_VERDICTS)[number];

const aiReviewSchema = z
  .object({
    episode_id: z.string(),
    // An unexpected or missing status shows as "status not known", never as a wrong state.
    status: z.enum(["pending", "reviewed", "unknown", "failed"]).nullish().catch(null),
    // An unexpected verdict or confidence shows as no verdict, never as a wrong word.
    verdict: z.enum(AI_REVIEW_VERDICTS).nullish().catch(null),
    reason: z.string().nullish(),
    confidence: z.enum(["low", "medium", "high"]).nullish().catch(null),
    model: z.string().nullish(),
    prompt_version: z.string().nullish(),
    requested_at: z.string().nullish(),
    updated_at: z.string().nullish(),
    unknown_reason: z.string().nullish(),
    error: z.string().nullish(),
  })
  .loose();

export type AiReview = z.infer<typeof aiReviewSchema>;

const repeatCountSchema = z
  .object({
    count: z.number(),
    earlier_count: z.number(),
    first_onset: z.string().nullish(),
    last_onset: z.string().nullish(),
  })
  .loose();

export type RepeatCount = z.infer<typeof repeatCountSchema>;

export const NO_LEVEL_REASONS = [
  "detector_gives_no_level",
  "level_missing",
  "width_missing",
  "too_many_episodes",
] as const;
export type NoLevelReason = (typeof NO_LEVEL_REASONS)[number];

const episodeRepeatsSchema = z
  .object({
    episode_id: z.string(),
    detector_id: z.string(),
    channel: z.string(),
    window_days: z.number(),
    window_start: z.string(),
    window_end: z.string(),
    source: z.string(),
    includes_shadow: z.boolean(),
    same_detector: repeatCountSchema,
    same_level: repeatCountSchema.nullish(),
    level_rule: z.string().nullish(),
    // An unknown reason shows no sentence rather than failing the whole card.
    no_level_reason: z.enum(NO_LEVEL_REASONS).nullish().catch(null),
    others_without_level: z.number().nullish(),
  })
  .loose();

export type EpisodeRepeats = z.infer<typeof episodeRepeatsSchema>;

interface Scope {
  readonly tenant: string;
  readonly gh: string;
}

/** A non-2xx answer from an AI review or repeats call; `detail` is the server's code when sent. */
export class AiReviewHttpError extends Error {
  readonly status: number;
  readonly detail: string | null;

  constructor(status: number, detail: string | null, what: string) {
    super(detail ? `${what} failed (${status}: ${detail})` : `${what} failed (${status})`);
    this.name = "AiReviewHttpError";
    this.status = status;
    this.detail = detail;
  }
}

/** True when the POST was refused because the AI review flag is off (409 ai_review_disabled). */
export function isAiReviewDisabled(error: unknown): boolean {
  return (
    error instanceof AiReviewHttpError &&
    error.status === 409 &&
    error.detail === "ai_review_disabled"
  );
}

async function readDetail(res: Response): Promise<string | null> {
  const body: unknown = await res.json().catch(() => null);
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail?: unknown }).detail;
    return typeof detail === "string" ? detail : null;
  }
  return null;
}

function episodeUrl(prefix: string, recordId: string, suffix: string, scope: Scope): string {
  const query = new URLSearchParams({ tenant_id: scope.tenant, greenhouse_id: scope.gh });
  return `/api/bff/${prefix}/episodes/${encodeURIComponent(recordId)}/${suffix}?${query}`;
}

/** The current AI review; null when none exists yet (404). */
export async function fetchAiReview(
  recordId: string,
  scope: Scope,
  signal?: AbortSignal,
): Promise<AiReview | null> {
  const res = await fetch(episodeUrl("feedback", recordId, "ai-review", scope), { signal });
  if (res.status === 404) return null;
  if (!res.ok) throw new AiReviewHttpError(res.status, await readDetail(res), "AI review request");
  return aiReviewSchema.parse(await res.json());
}

/** Ask for an AI review (202); the worker runs it. 409 carries `ai_review_disabled` or `not_reviewable`. */
export async function requestAiReview(recordId: string, scope: Scope): Promise<AiReview> {
  const res = await fetch(episodeUrl("feedback", recordId, "ai-review", scope), {
    method: "POST",
  });
  if (!res.ok) throw new AiReviewHttpError(res.status, await readDetail(res), "AI review request");
  return aiReviewSchema.parse(await res.json());
}

/** The repeat facts of one persisted episode; null when the episode is unknown (404). */
export async function fetchEpisodeRepeats(
  recordId: string,
  scope: Scope,
  signal?: AbortSignal,
): Promise<EpisodeRepeats | null> {
  const res = await fetch(episodeUrl("anomalies", recordId, "repeats", scope), { signal });
  if (res.status === 404) return null;
  if (!res.ok) throw new AiReviewHttpError(res.status, await readDetail(res), "Repeat facts");
  return episodeRepeatsSchema.parse(await res.json());
}

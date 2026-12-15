/**
 * Knowledge-base review data access via the guarded BFF route
 * `/api/bff/kb/review/` (ADR-066 section 15.3 contract, section 15.5 gate).
 * Built against the contract with loose zod schemas, not generated types.
 */

import { z } from "zod";

export const KB_COLLECTIONS = [
  "crop_climate",
  "sensor_relations",
  "fault_patterns",
  "alert_playbooks",
  "greenhouse_profile",
] as const;
export type KbCollection = (typeof KB_COLLECTIONS)[number];

export const KB_REVIEW_STATUSES = ["unreviewed", "reviewed", "rejected"] as const;
export type KbReviewStatus = (typeof KB_REVIEW_STATUSES)[number];

export const KB_LICENCE_STATUSES = ["unchecked", "checked"] as const;
export type KbLicenceStatus = (typeof KB_LICENCE_STATUSES)[number];

export type KbDecision = "approve" | "reject";

const BASE = "/api/bff/kb/review";

/** A row id may come as an integer or a uuid; the page always works with its string form. */
const idSchema = z.union([z.string(), z.number()]).transform((value) => String(value));

const summarySchema = z
  .object({
    id: idSchema,
    chunk_id: z.string(),
    scope: z.string(),
    greenhouse_id: z.string().nullish(),
    collection: z.string(),
    title: z.string(),
    source: z.string(),
    licence: z.string(),
    licence_status: z.string(),
    text_origin: z.string(),
    language: z.string(),
    crop: z.string().nullish(),
    stage: z.string().nullish(),
    detector: z.string().nullish(),
    sensor_type: z.string().nullish(),
    version: z.number(),
    review_status: z.string(),
    reviewed_by: z.string().nullish(),
    review_date: z.string().nullish(),
    stale_review: z.boolean(),
    text_hash: z.string(),
    updated_at: z.string().nullish(),
  })
  .loose();

export type KbChunkSummary = z.infer<typeof summarySchema>;

const chunkSchema = summarySchema.extend({ body: z.string() }).loose();

export type KbChunk = z.infer<typeof chunkSchema>;

const eventSchema = z
  .object({
    action: z.string(),
    previous_status: z.string().nullish(),
    new_status: z.string().nullish(),
    reviewer_id: z.string().nullish(),
    text_hash: z.string().nullish(),
    note: z.string().nullish(),
    created_at: z.string(),
  })
  .loose();

export type KbChunkEvent = z.infer<typeof eventSchema>;

const listSchema = z.object({ items: z.array(summarySchema), total: z.number() }).loose();
export type KbChunkList = z.infer<typeof listSchema>;

const chunkResponseSchema = z.object({ chunk: chunkSchema, history: z.array(eventSchema) }).loose();
export type KbChunkResponse = z.infer<typeof chunkResponseSchema>;

const decisionResponseSchema = z.object({ chunk: chunkSchema, event: eventSchema }).loose();
export type KbDecisionResponse = z.infer<typeof decisionResponseSchema>;

const errorBodySchema = z
  .object({
    detail: z
      .union([z.string(), z.object({ reason: z.string().optional() }).loose(), z.unknown()])
      .optional(),
  })
  .loose();

/** An HTTP error of a review call: carries the status and, for a 409, `detail.reason`. */
export class KbReviewError extends Error {
  readonly status: number;
  readonly reason: string | null;

  constructor(message: string, status: number, reason: string | null) {
    super(message);
    this.name = "KbReviewError";
    this.status = status;
    this.reason = reason;
  }
}

async function toError(res: Response, what: string): Promise<KbReviewError> {
  const parsed = errorBodySchema.safeParse(await res.json().catch(() => ({})));
  const detail = parsed.success ? parsed.data.detail : undefined;
  let reason: string | null = null;
  if (detail && typeof detail === "object" && "reason" in detail) {
    const value = (detail as { reason?: unknown }).reason;
    reason = typeof value === "string" ? value : null;
  }
  const text = typeof detail === "string" ? `: ${detail}` : "";
  return new KbReviewError(`${what} failed (${res.status})${text}`, res.status, reason);
}

export interface FetchChunksParams {
  readonly tenant: string;
  /** Omitted from the query when null: every status. */
  readonly status: KbReviewStatus | null;
  readonly collection: KbCollection | null;
  readonly licenceStatus: KbLicenceStatus | null;
  readonly limit: number;
  readonly offset: number;
}

export async function fetchChunks(params: FetchChunksParams): Promise<KbChunkList> {
  const query = new URLSearchParams({ tenant_id: params.tenant });
  if (params.status) query.set("status", params.status);
  if (params.collection) query.set("collection", params.collection);
  if (params.licenceStatus) query.set("licence_status", params.licenceStatus);
  query.set("limit", String(params.limit));
  query.set("offset", String(params.offset));
  const res = await fetch(`${BASE}/chunks?${query}`, { cache: "no-store" });
  if (!res.ok) throw await toError(res, "Chunk list request");
  return listSchema.parse(await res.json());
}

export async function fetchChunk(params: {
  readonly tenant: string;
  readonly id: string;
}): Promise<KbChunkResponse> {
  const query = new URLSearchParams({ tenant_id: params.tenant });
  const res = await fetch(`${BASE}/chunks/${encodeURIComponent(params.id)}?${query}`, {
    cache: "no-store",
  });
  if (!res.ok) throw await toError(res, "Chunk request");
  return chunkResponseSchema.parse(await res.json());
}

export interface DecisionInput {
  readonly tenant: string;
  readonly id: string;
  readonly decision: KbDecision;
  /** The text_hash of the chunk as displayed to the reviewer. */
  readonly textHash: string;
  readonly note: string;
}

export async function submitDecision(input: DecisionInput): Promise<KbDecisionResponse> {
  const note = input.note.trim();
  const res = await fetch(`${BASE}/chunks/${encodeURIComponent(input.id)}/decision`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    cache: "no-store",
    body: JSON.stringify({
      tenant_id: input.tenant,
      decision: input.decision,
      text_hash: input.textHash,
      note: note === "" ? null : note,
    }),
  });
  if (!res.ok) throw await toError(res, "Decision");
  return decisionResponseSchema.parse(await res.json());
}

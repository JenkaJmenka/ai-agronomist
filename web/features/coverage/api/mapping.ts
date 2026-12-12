/**
 * F2 sensor mapping assistant via the BFF (ADR-041 §5.6).
 *
 * Developed against the ADR contract with loose zod schemas at this boundary.
 * Every error throws the API's `detail` (an error code such as `daily_cap`);
 * `lib/mapping-errors.ts` turns it into plain words.
 */

import { z } from "zod";

export const mappingProposalSchema = z
  .object({
    id: z.number(),
    channel_key: z.string(),
    status: z.string(),
    role: z.string().nullable().optional(),
    quantity: z.string().nullable().optional(),
    unit: z.string().nullable().optional(),
    location: z.string().nullable().optional(),
    confidence: z.string().nullable().optional(),
    evidence_refs: z.array(z.unknown()).nullable().optional(),
    unknown_reason: z.string().nullable().optional(),
  })
  .loose();

export type MappingProposal = z.infer<typeof mappingProposalSchema>;

export const mappingRunSchema = z
  .object({
    id: z.string(),
    status: z.string(),
    created_at: z.string(),
    requested_by: z.string(),
    channel_keys: z.array(z.string()),
    unknown_reason: z.string().nullable().optional(),
    error: z.string().nullable().optional(),
    /** `evN` ref → channel key of the stored pack (ADR-057 D2); null when the run has no pack. */
    evidence_ref_keys: z.record(z.string(), z.string()).nullable().optional(),
    proposals: z.array(mappingProposalSchema).default([]),
  })
  .loose();

export type MappingRun = z.infer<typeof mappingRunSchema>;

const mappingRunsResponseSchema = z
  .object({
    enabled: z.boolean(),
    /** Current `LLM_MAX_SERIES_LEN`: unclassified channels one run covers (ADR-057 D3). */
    pack_item_cap: z.number().int().nullable().optional(),
    runs: z.array(mappingRunSchema),
  })
  .loose();

export type MappingRunsResponse = z.infer<typeof mappingRunsResponseSchema>;

export interface StartMappingRunInput {
  readonly tenant: string;
  readonly gh: string;
  readonly operator_id: string;
}

/** Body of PUT …/proposals/{id}; descriptor fields replace the proposal's on an edited confirm. */
export interface DecideProposalInput {
  readonly tenant: string;
  readonly gh: string;
  readonly proposal_id: number;
  readonly operator_id: string;
  readonly decision: "confirm" | "reject";
  readonly role: string | null;
  readonly quantity: string | null;
  readonly unit: string | null;
  readonly location: string | null;
}

async function errorDetail(res: Response, fallback: string): Promise<string> {
  const detail = await res
    .json()
    .then((body: { detail?: unknown }) => body.detail)
    .catch(() => undefined);
  return typeof detail === "string" ? detail : `${fallback} (${res.status})`;
}

function mappingPath(gh: string): string {
  return `/api/bff/greenhouses/${encodeURIComponent(gh)}/channel-mapping`;
}

export async function fetchMappingRuns(params: {
  tenant: string;
  gh: string;
}): Promise<MappingRunsResponse> {
  const query = new URLSearchParams({ tenant_id: params.tenant, limit: "10" });
  const res = await fetch(`${mappingPath(params.gh)}/runs?${query}`);
  if (!res.ok) throw new Error(await errorDetail(res, "Suggestions request failed"));
  return mappingRunsResponseSchema.parse(await res.json());
}

export async function startMappingRun(input: StartMappingRunInput): Promise<MappingRun> {
  const res = await fetch(`${mappingPath(input.gh)}/runs`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ tenant_id: input.tenant, operator_id: input.operator_id }),
  });
  if (!res.ok) throw new Error(await errorDetail(res, "Starting suggestions failed"));
  return mappingRunSchema.parse(await res.json());
}

export async function decideProposal(input: DecideProposalInput): Promise<MappingProposal> {
  const { tenant, gh, proposal_id, ...rest } = input;
  const res = await fetch(`${mappingPath(gh)}/proposals/${proposal_id}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ tenant_id: tenant, ...rest }),
  });
  if (!res.ok) throw new Error(await errorDetail(res, "Saving the decision failed"));
  return mappingProposalSchema.parse(await res.json());
}

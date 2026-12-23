/** Greenhouse regime periods (ADR-107 D10) via the BFF: empty and no-crop day ranges. */

import { z } from "zod";

import type { components } from "@/lib/api-types.gen";

/** `RegimePeriodItem` of web/openapi.json; `end_date` null is an open period. */
const regimePeriodSchema = z
  .object({
    id: z.string(),
    kind: z.string(),
    start_date: z.string(),
    end_date: z.string().nullable().optional(),
    created_at: z.string(),
    updated_at: z.string(),
  })
  .loose();

/** `RegimePeriodsResponse` of web/openapi.json. */
const regimePeriodsResponseSchema = z
  .object({
    tenant_id: z.string(),
    greenhouse_id: z.string(),
    periods: z.array(regimePeriodSchema),
  })
  .loose();

export type RegimePeriod = z.infer<typeof regimePeriodSchema>;
export type RegimePeriodsResponse = z.infer<typeof regimePeriodsResponseSchema>;
export type RegimeKind = components["schemas"]["RegimePeriodBody"]["kind"];

/** What the form sends; the tenant is added here (the BFF overwrites it with the session's). */
export interface RegimePeriodInput {
  readonly kind: RegimeKind;
  readonly start_date: string;
  readonly end_date: string | null;
}

interface Scope {
  readonly tenant: string;
  readonly gh: string;
}

function baseUrl(gh: string): string {
  return `/api/bff/greenhouses/${encodeURIComponent(gh)}/regime-periods`;
}

/** Throws an Error carrying the server's detail when it is a string (e.g. the 409 overlap text). */
async function ensureOk(res: Response): Promise<void> {
  if (res.ok) return;
  const detail = await res
    .json()
    .then((body: { detail?: unknown }) => body.detail)
    .catch(() => undefined);
  throw new Error(typeof detail === "string" ? detail : `Request failed (${res.status})`);
}

function body(tenant: string, input: RegimePeriodInput): string {
  const payload: components["schemas"]["RegimePeriodBody"] = {
    tenant_id: tenant,
    kind: input.kind,
    start_date: input.start_date,
    end_date: input.end_date,
  };
  return JSON.stringify(payload);
}

export async function fetchRegimePeriods(
  options: Scope & { readonly signal?: AbortSignal },
): Promise<RegimePeriodsResponse> {
  const qs = new URLSearchParams({ tenant_id: options.tenant });
  const res = await fetch(`${baseUrl(options.gh)}?${qs}`, { signal: options.signal });
  await ensureOk(res);
  return regimePeriodsResponseSchema.parse(await res.json());
}

export async function createRegimePeriod(
  options: Scope & { readonly input: RegimePeriodInput },
): Promise<RegimePeriod> {
  const res = await fetch(baseUrl(options.gh), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body(options.tenant, options.input),
  });
  await ensureOk(res);
  return regimePeriodSchema.parse(await res.json());
}

export async function updateRegimePeriod(
  options: Scope & { readonly id: string; readonly input: RegimePeriodInput },
): Promise<RegimePeriod> {
  const res = await fetch(`${baseUrl(options.gh)}/${encodeURIComponent(options.id)}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: body(options.tenant, options.input),
  });
  await ensureOk(res);
  return regimePeriodSchema.parse(await res.json());
}

export async function deleteRegimePeriod(options: Scope & { readonly id: string }): Promise<void> {
  const qs = new URLSearchParams({ tenant_id: options.tenant });
  const res = await fetch(`${baseUrl(options.gh)}/${encodeURIComponent(options.id)}?${qs}`, {
    method: "DELETE",
  });
  await ensureOk(res);
}

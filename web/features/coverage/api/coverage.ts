/**
 * Sensors & coverage data access via the BFF (ADR-041 §3.2, §3.3).
 *
 * Developed against the ADR contract, not the generated types: every response
 * is parsed with a loose zod schema at this boundary.
 */

import { z } from "zod";

export const siteChannelSchema = z
  .object({
    channel_key: z.string(),
    role: z.string(),
    quantity: z.string().nullable().optional(),
    unit: z.string().nullable().optional(),
    location: z.string().nullable().optional(),
    declared_by: z.string(),
    status: z.string(),
    status_reason: z.string().nullable().optional(),
    last_seen: z.string().nullable().optional(),
  })
  .loose();

export type SiteChannel = z.infer<typeof siteChannelSchema>;

const channelsResponseSchema = z.object({ channels: z.array(siteChannelSchema) }).loose();

export const siteDetectorSchema = z
  .object({
    detector_id: z.string(),
    binding_key: z.string(),
    state: z.string(),
    state_reason: z.string().nullable().optional(),
    /** Effective: enabled in code, not muted, not forced off on the server. */
    alerting_enabled: z.boolean(),
    /** Operator mute of this detector kind at this greenhouse (all bindings). */
    muted: z.boolean().default(false),
    /**
     * Server-wide switch SITE_DETECTOR_ALERTING_FORCE_OFF; wins over everything.
     * No default: a payload without it (older API) is unknown, and the UI then
     * offers no mute button rather than assuming the switch is off.
     */
    forced_off: z.boolean().optional(),
  })
  .loose();

export type SiteDetector = z.infer<typeof siteDetectorSchema>;

const detectorsResponseSchema = z.object({ detectors: z.array(siteDetectorSchema) }).loose();

export const detectorMuteResponseSchema = z
  .object({
    detector_id: z.string(),
    muted: z.boolean(),
    muted_by: z.string().nullable().optional(),
    muted_at: z.string().nullable().optional(),
    forced_off: z.boolean().default(false),
    alerting_enabled: z.boolean(),
  })
  .loose();

export type DetectorMuteResult = z.infer<typeof detectorMuteResponseSchema>;

/** Body of PUT …/detectors/{detector_id}/mute; one mute covers every binding of the kind. */
export interface DetectorMuteInput {
  readonly gh: string;
  readonly tenant_id: string;
  readonly detector_id: string;
  readonly muted: boolean;
  readonly operator_id: string;
}

export const vocabularySchema = z
  .object({
    roles: z.array(z.string()),
    roles_without_quantity: z.array(z.string()),
    quantities: z.array(
      z
        .object({
          quantity: z.string(),
          roles: z.array(z.string()),
          units: z.array(z.string()),
        })
        .loose(),
    ),
    location_pattern: z.string(),
  })
  .loose();

export type ChannelVocabulary = z.infer<typeof vocabularySchema>;

export type DeclarationAction = "declare" | "reset" | "confirm_absent";

/** Body of PUT …/channels/declaration; descriptor fields are null unless `declare`. */
export interface ChannelDeclarationInput {
  readonly gh: string;
  readonly tenant_id: string;
  readonly channel_key: string;
  readonly operator_id: string;
  readonly action: DeclarationAction;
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

function ghPath(gh: string): string {
  return `/api/bff/greenhouses/${encodeURIComponent(gh)}`;
}

export async function fetchChannels(params: {
  tenant: string;
  gh: string;
}): Promise<SiteChannel[]> {
  const query = new URLSearchParams({ tenant_id: params.tenant });
  const res = await fetch(`${ghPath(params.gh)}/channels?${query}`);
  if (!res.ok) throw new Error(await errorDetail(res, "Channels request failed"));
  return channelsResponseSchema.parse(await res.json()).channels;
}

export async function fetchDetectors(params: {
  tenant: string;
  gh: string;
}): Promise<SiteDetector[]> {
  const query = new URLSearchParams({ tenant_id: params.tenant });
  const res = await fetch(`${ghPath(params.gh)}/detectors?${query}`);
  if (!res.ok) throw new Error(await errorDetail(res, "Detectors request failed"));
  return detectorsResponseSchema.parse(await res.json()).detectors;
}

export async function fetchVocabulary(params: { gh: string }): Promise<ChannelVocabulary> {
  const res = await fetch(`${ghPath(params.gh)}/channels/vocabulary`);
  if (!res.ok) throw new Error(await errorDetail(res, "Vocabulary request failed"));
  return vocabularySchema.parse(await res.json());
}

export async function putChannelDeclaration(input: ChannelDeclarationInput): Promise<SiteChannel> {
  const { gh, ...body } = input;
  const res = await fetch(`${ghPath(gh)}/channels/declaration`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(await errorDetail(res, "Saving the channel failed"));
  return siteChannelSchema.parse(await res.json());
}

export async function putDetectorMute(input: DetectorMuteInput): Promise<DetectorMuteResult> {
  const { gh, detector_id, ...body } = input;
  const res = await fetch(`${ghPath(gh)}/detectors/${encodeURIComponent(detector_id)}/mute`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(await errorDetail(res, "Changing the alerting mute failed"));
  return detectorMuteResponseSchema.parse(await res.json());
}

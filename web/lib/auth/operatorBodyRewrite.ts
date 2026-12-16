/**
 * Stamps the session operator into the JSON body of the routes that record
 * who did something (review PR-328 M1, ADR-076 §2 "Operator id"): channel
 * declaration, channel-mapping runs and proposal decisions, the detector mute,
 * and the feedback verdicts. The browser keeps sending `operator_id`; the BFF
 * value always wins, the same overwrite-don't-reject rule as `tenant_id`
 * (`tenantBodyRewrite.ts`).
 *
 * Only these routes: elsewhere an `operator_id` may name someone other than
 * the caller (`/api/feedback/record-outcome` evaluates a given operator's past
 * feedback), so a blanket rewrite would change what those requests mean.
 */

/** Upstream path suffixes (after `/api/`) whose `operator_id` is the caller. */
const OPERATOR_STAMPED_PATHS: readonly RegExp[] = [
  /^\/api\/greenhouses\/[^/]+\/channels\/declaration$/,
  /^\/api\/greenhouses\/[^/]+\/channel-mapping\/runs$/,
  /^\/api\/greenhouses\/[^/]+\/channel-mapping\/proposals\/[^/]+$/,
  /^\/api\/greenhouses\/[^/]+\/detectors\/[^/]+\/mute$/,
  /^\/api\/feedback\/(?:mark|mark-anomaly|episode-verdict)$/,
];

/**
 * Whether `apiPath`, sent as `/api/<apiPath>` (see `forwardToUpstream.ts`),
 * lands on a route whose `operator_id` must come from the session. Judged on
 * the path `new URL` would send, percent-decoded once, repeated slashes read
 * as one, without regard to case (as `kbReviewPath.ts` does).
 */
export function isOperatorStampedPath(apiPath: string): boolean {
  const { pathname } = new URL(`/api/${apiPath}`, "http://upstream.invalid");
  let decoded: string;
  try {
    decoded = decodeURIComponent(pathname);
  } catch {
    decoded = pathname;
  }
  const normalized = decoded.replace(/\/+/g, "/").replace(/\/$/, "").toLowerCase();
  return OPERATOR_STAMPED_PATHS.some((pattern) => pattern.test(normalized));
}

/**
 * Sets `operator_id` in a JSON object body to the session operator, adding
 * it when the client left it out (the field is required on every stamped
 * route). Malformed JSON or a non-object body passes through byte-for-byte:
 * upstream rejects it.
 */
export function overwriteOperatorIdInJsonBody(rawBody: string, operatorId: string): string {
  let parsed: unknown;
  try {
    parsed = JSON.parse(rawBody);
  } catch {
    return rawBody;
  }
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
    return rawBody;
  }
  return JSON.stringify({ ...parsed, operator_id: operatorId });
}

/** Request header `proxy.ts` stamps with the session operator (URI-encoded). */
export const OPERATOR_HEADER = "x-operator-id";

/** Header value for `proxy.ts`: URI-encoded so a non-Latin-1 email fits in a header. */
export function encodeOperatorHeader(operatorId: string): string {
  return encodeURIComponent(operatorId);
}

/** Reads the header `proxy.ts` stamped; `null` when absent or not decodable. */
export function decodeOperatorHeader(value: string | null): string | null {
  if (!value) return null;
  try {
    return decodeURIComponent(value);
  } catch {
    return null;
  }
}

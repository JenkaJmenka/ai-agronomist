/**
 * Path rules for the knowledge-base review API (ADR-070 D1 and D5). Pure: no
 * import of next, auth or env, so both BFF routes and their tests share it.
 *
 * - `kbReviewApiPath` builds the upstream path for the dedicated review route
 *   from an allow-list per segment. No dot, percent sign, slash, backslash or
 *   control character can pass, so `new URL` cannot move the path out of
 *   `/api/kb/review/`, whether Next hands the segments decoded or not.
 * - `isKbReviewUpstreamPath` tells the generic route whether a path it would
 *   forward lands on the review API, judged on the path `new URL` would send.
 */

const SEGMENT_PATTERN = /^[A-Za-z0-9_-]{1,128}$/;
const REVIEW_ROOT = "/api/kb/review";

/** `kb/review/<segments>` when every segment is allowed, otherwise `null`. */
export function kbReviewApiPath(path: readonly string[]): string | null {
  if (path.length === 0) return null;
  if (!path.every((segment) => SEGMENT_PATTERN.test(segment))) return null;
  return `kb/review/${path.join("/")}`;
}

/**
 * Whether `apiPath`, sent as `/api/<apiPath>` (the computation of
 * `forwardToUpstream.ts`), resolves to `/api/kb/review` or below: the resolved
 * pathname, percent-decoded once, repeated slashes read as one, compared
 * without regard to case.
 */
export function isKbReviewUpstreamPath(apiPath: string): boolean {
  const { pathname } = new URL(`/api/${apiPath}`, "http://upstream.invalid");
  let decoded: string;
  try {
    decoded = decodeURIComponent(pathname);
  } catch {
    decoded = pathname;
  }
  const normalized = decoded.replace(/\/+/g, "/").toLowerCase();
  return normalized === REVIEW_ROOT || normalized.startsWith(`${REVIEW_ROOT}/`);
}

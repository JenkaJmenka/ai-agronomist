/**
 * The one rule that turns a session email into the `operator_id` the API
 * records on committing actions. Pure (no React, no next, no auth) so the
 * browser hook (`SessionOperatorContext`) and the BFF (`proxy.ts`, the
 * catch-all route) apply exactly the same rule.
 */

/** Sent when there is no session email (tests, a render during sign-out). */
export const FALLBACK_OPERATOR_ID = "operator";

/** The API caps `operator_id` at 255 characters. */
export const OPERATOR_ID_MAX = 255;

/**
 * The trimmed email cut to 255 code points, or `"operator"` when there is
 * none. Cutting by code points (not UTF-16 units) never leaves half of a
 * surrogate pair, which PostgreSQL would reject as invalid UTF-8.
 */
export function operatorIdFromEmail(email: string | null | undefined): string {
  const trimmed = email?.trim();
  if (!trimmed) return FALLBACK_OPERATOR_ID;
  const codePoints = Array.from(trimmed);
  return codePoints.length > OPERATOR_ID_MAX
    ? codePoints.slice(0, OPERATOR_ID_MAX).join("")
    : trimmed;
}

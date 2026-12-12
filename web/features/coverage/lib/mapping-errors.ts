/** F2 error codes (ADR-041 §5.6 API details, §5.1 run errors) in plain words. */

type Plain = string | ((rest: string) => string);

/** A Map, not an object literal: "constructor" or "toString" must not look like codes. */
const PLAIN: ReadonlyMap<string, Plain> = new Map<string, Plain>([
  ["f2_disabled", "AI role suggestions are turned off for this installation."],
  [
    "run_in_progress",
    "Suggestions are already being worked on for this greenhouse. Wait for them.",
  ],
  [
    "no_targets",
    "There are no channels to suggest roles for: every unclassified channel already has an open suggestion or a role.",
  ],
  [
    "daily_cap",
    "The daily limit of AI requests for your organisation is reached. Try again tomorrow.",
  ],
  [
    "publish_failed",
    "The request could not be handed to the AI worker. Try again in a few minutes.",
  ],
  ["llm_disabled", "AI role suggestions were turned off before this request ran."],
  ["stale_pending", "This request took too long and was stopped. Start a new one."],
  ["proposal_not_open", "This suggestion was already decided."],
  ["needs_descriptor", "A suggestion without a role can only be confirmed with a role you set."],
  [
    "invalid_descriptor",
    (rule) =>
      `The fields do not fit together${rule ? ` (${rule.replaceAll("_", " ")})` : ""}. Check them and confirm again.`,
  ],
]);

/** Plain message for an error code (`code` or `code:<detail>`); an unknown code is shown as it came. */
export function plainMappingError(detail: string): string {
  const colon = detail.indexOf(":");
  const code = colon === -1 ? detail : detail.slice(0, colon);
  const rest = colon === -1 ? "" : detail.slice(colon + 1);
  const plain = PLAIN.get(code);
  if (plain === undefined) return detail;
  return typeof plain === "string" ? plain : plain(rest);
}

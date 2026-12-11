/** F2 error codes (ADR-041 §5.6 API details, §5.1 run errors) in plain words. */

const PLAIN: Readonly<Record<string, string>> = {
  f2_disabled: "AI role suggestions are turned off for this installation.",
  run_in_progress: "Suggestions are already being worked on for this greenhouse. Wait for them.",
  no_targets:
    "There are no channels to suggest roles for: every unclassified channel already has an open suggestion or a role.",
  daily_cap: "The daily limit of AI requests for your organisation is reached. Try again tomorrow.",
  publish_failed: "The request could not be handed to the AI worker. Try again in a few minutes.",
  llm_disabled: "AI role suggestions were turned off before this request ran.",
  stale_pending: "This request took too long and was stopped. Start a new one.",
  proposal_not_open: "This suggestion was already decided.",
  needs_descriptor: "A suggestion without a role can only be confirmed with a role you set.",
};

/** Plain message for an error code; an unknown code is shown as it came. */
export function plainMappingError(detail: string): string {
  const code = detail.split(":")[0] ?? detail;
  return PLAIN[code] ?? detail;
}

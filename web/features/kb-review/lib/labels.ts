import type { KbDecisionResponse, KbReviewError } from "@/features/kb-review/api/kbReview";
import type { Severity } from "@/lib/severity";

/** Chip colour of a review status; an unknown value is neutral. */
export function reviewStatusSeverity(status: string): Severity {
  if (status === "reviewed") return "normal";
  if (status === "rejected") return "critical";
  if (status === "unreviewed") return "warning";
  return "unclassified";
}

/** An empty applicability value means "any" (ADR-066 section 4.2). */
export function orAny(value: string | null | undefined): string {
  return value && value.trim() !== "" ? value : "any";
}

/** Where a chunk lives: `shared`, or its greenhouse. */
export function scopeLabel(scope: string, greenhouseId: string | null | undefined): string {
  if (scope === "shared" || !greenhouseId) return "shared";
  return greenhouseId;
}

export const TEXT_CHANGED_MESSAGE =
  "The text changed since you opened it. Nothing was recorded. Read it again.";

function statusOf(error: Error): number | null {
  return "status" in error && typeof error.status === "number" ? error.status : null;
}

function reasonOf(error: Error): string | null {
  return "reason" in error ? ((error as KbReviewError).reason ?? null) : null;
}

/** The sentence shown for a failed decision; nothing was recorded in any of these cases. */
export function describeDecisionError(error: Error): { text: string; isConflict: boolean } {
  const status = statusOf(error);
  const reason = reasonOf(error);
  if (status === 409 && reason === "text_changed") {
    return { text: TEXT_CHANGED_MESSAGE, isConflict: true };
  }
  if (status === 409 && reason === "retired") {
    return {
      text: "This chunk has been retired and can no longer be decided. Nothing was recorded.",
      isConflict: true,
    };
  }
  if (status === 409 && reason === "not_reviewable") {
    return {
      text: "This chunk cannot be reviewed on this page. Nothing was recorded.",
      isConflict: true,
    };
  }
  return {
    text: `The decision failed (HTTP ${status ?? "error"}). Nothing changed. ${error.message}`,
    isConflict: false,
  };
}

/** What the server recorded, in one line. */
export function describeDecisionResult(result: KbDecisionResponse): string {
  const { event, chunk } = result;
  const verb = event.action === "reject" ? "Rejected" : "Approved";
  const who = event.reviewer_id ? ` by ${event.reviewer_id}` : "";
  return `${verb}${who}: "${chunk.title}" is now ${event.new_status ?? chunk.review_status}.`;
}

export function statusOfError(error: Error | null): number | null {
  return error ? statusOf(error) : null;
}

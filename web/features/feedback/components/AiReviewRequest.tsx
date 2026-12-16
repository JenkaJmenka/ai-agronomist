"use client";

import { TwoStepConfirm } from "@/components/ui/TwoStepConfirm";
import { AiReviewHttpError, isAiReviewDisabled } from "@/features/feedback/api/ai-review";
import { useRequestAiReview } from "@/features/feedback/hooks/useRequestAiReview";

function requestErrorText(error: Error): string {
  if (error instanceof AiReviewHttpError && error.detail === "not_reviewable") {
    return "This episode cannot be reviewed by the AI.";
  }
  // The server could not hand the job to the worker; it marks the row failed (publish_failed).
  if (
    error instanceof AiReviewHttpError &&
    error.status === 503 &&
    error.detail === "publish_failed"
  ) {
    return "The AI review could not be started. Try again in a minute.";
  }
  return "Could not request the AI review. Try again.";
}

/**
 * The "Request AI review" action behind the two-step confirm (it spends a paid model call,
 * ADR-085 §6). A 409 `ai_review_disabled` replaces it with a plain notice and no action.
 */
export function AiReviewRequest({
  recordId,
  triggerLabel = "Request AI review",
}: {
  readonly recordId: string;
  readonly triggerLabel?: string;
}) {
  const mutation = useRequestAiReview(recordId);

  if (mutation.error && isAiReviewDisabled(mutation.error)) {
    return (
      <p data-testid="ai-review-disabled" className="text-sm text-text-muted">
        AI review is switched off.
      </p>
    );
  }

  return (
    <div data-testid="ai-review-request" className="space-y-2">
      <TwoStepConfirm
        triggerLabel={triggerLabel}
        warning="The AI checks this alert with a paid model call. Its answer is a suggestion, not a human agronomist's opinion."
        confirmLabel="Request AI review"
        onConfirm={() => mutation.mutate()}
        isBusy={mutation.isPending}
        testId="ai-review-request"
      />
      {mutation.error ? (
        <p role="alert" data-testid="ai-review-request-error" className="text-sm text-sev-critical">
          {requestErrorText(mutation.error)}
        </p>
      ) : null}
    </div>
  );
}

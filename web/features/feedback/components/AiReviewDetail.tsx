"use client";

import { Skeleton } from "@/components/ui/Skeleton";
import type { AiReview, AiReviewVerdict } from "@/features/feedback/api/ai-review";
import { AiReviewRequest } from "@/features/feedback/components/AiReviewRequest";
import { useAiReview } from "@/features/feedback/hooks/useAiReview";

/** The verdict in words (ADR-085 §5.1). */
export const AI_VERDICT_WORDS: Record<AiReviewVerdict, string> = {
  plausible_fault: "Plausible fault",
  likely_false_alarm: "Likely false alarm",
  cannot_tell: "Cannot tell",
};

function provenance(review: AiReview) {
  const text = [
    review.model ? `Model ${review.model}` : "",
    review.prompt_version ? `prompt ${review.prompt_version}` : "",
  ]
    .filter(Boolean)
    .join(" · ");
  if (!text) return null;
  return (
    <p data-testid="ai-review-model" className="text-xs text-text-muted">
      {text}
    </p>
  );
}

/**
 * One key for the request action in the empty and the failed/unknown branch: a failed publish
 * (503 publish_failed) refetches into the failed branch, and the same key keeps AiReviewRequest
 * mounted there, so its mutation error stays visible.
 */
const REQUEST_KEY = "ai-review-request";

/** The AI review of one episode: loading, error, empty (404), pending, final states. */
export function AiReviewDetail({ recordId }: { readonly recordId: string }) {
  const query = useAiReview(recordId);

  if (query.isLoading) {
    return (
      <div data-testid="ai-review-loading">
        <Skeleton className="h-24 w-full" />
      </div>
    );
  }
  if (query.isError) {
    return (
      <p role="alert" data-testid="ai-review-error" className="text-sm text-sev-critical">
        Could not load the AI review.
      </p>
    );
  }
  const review = query.data;
  if (!review) {
    return (
      <div className="space-y-2">
        <p data-testid="ai-review-empty" className="text-sm text-text-muted">
          No AI review yet.
        </p>
        <AiReviewRequest key={REQUEST_KEY} recordId={recordId} />
      </div>
    );
  }
  if (review.status === "pending") {
    return (
      <p data-testid="ai-review-pending" className="text-sm text-text-muted">
        AI review in progress
      </p>
    );
  }
  if (review.status === "unknown" || review.status === "failed") {
    return (
      <div className="space-y-2">
        <p data-testid={`ai-review-${review.status}`} className="text-sm text-text-muted">
          {review.status === "unknown"
            ? "The AI gave no usable answer for this alert."
            : "The AI review could not be completed."}
        </p>
        {provenance(review)}
        <AiReviewRequest
          key={REQUEST_KEY}
          recordId={recordId}
          triggerLabel="Request a new AI review"
        />
      </div>
    );
  }
  if (review.status === "reviewed") {
    return (
      <div className="space-y-2" data-testid="ai-review-result">
        <p data-testid="ai-review-verdict" className="text-base font-semibold">
          {review.verdict ? AI_VERDICT_WORDS[review.verdict] : "No verdict"}
        </p>
        {review.reason ? (
          <p data-testid="ai-review-reason" className="text-sm">
            {review.reason}
          </p>
        ) : null}
        {review.confidence ? (
          <p data-testid="ai-review-confidence" className="text-sm text-text-muted">
            Confidence: {review.confidence}
          </p>
        ) : null}
        {provenance(review)}
      </div>
    );
  }
  // A null, missing or unrecognised status: say so plainly, with no verdict and no action.
  return (
    <p data-testid="ai-review-status-unknown" className="text-sm text-text-muted">
      AI review status is not known.
    </p>
  );
}

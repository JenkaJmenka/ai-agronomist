"use client";

import { SidePanel } from "@/components/ui/SidePanel";
import { DetectorEvidence } from "@/features/anomalies/components/DetectorEvidence";
import { AI_REVIEW_LABEL } from "@/features/feedback/api/ai-review";
import { AiReviewDetail } from "@/features/feedback/components/AiReviewDetail";
import { RepeatFacts } from "@/features/feedback/components/RepeatFacts";

/**
 * The AI review of one alert episode in the shared right-hand side panel (ADR-085 §6, D8).
 * Opened only by the operator's click; the fixed label is always the first line.
 */
export function AiReviewPanel({
  recordId,
  onClose,
}: {
  readonly recordId: string;
  readonly onClose: () => void;
}) {
  return (
    <SidePanel
      title="AI review"
      titleId="ai-review-title"
      testId="ai-review-panel"
      closeTestId="ai-review-close"
      onClose={onClose}
    >
      <p data-testid="ai-review-label" className="text-sm font-medium text-text-muted">
        {AI_REVIEW_LABEL}
      </p>
      <AiReviewDetail recordId={recordId} />
      <RepeatFacts recordId={recordId} />
      <DetectorEvidence recordId={recordId} />
    </SidePanel>
  );
}

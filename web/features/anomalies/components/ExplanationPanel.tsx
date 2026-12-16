"use client";

import { SidePanel } from "@/components/ui/SidePanel";
import { ExplanationDetail } from "@/features/anomalies/components/ExplanationDetail";

/** Anomaly explanation in the shared right-hand side panel. */
export function ExplanationPanel({
  recordId,
  onClose,
}: {
  readonly recordId: string;
  readonly onClose: () => void;
}) {
  return (
    <SidePanel
      title="Why did this happen?"
      titleId="explanation-title"
      testId="explanation-panel"
      closeTestId="explanation-close"
      onClose={onClose}
    >
      <ExplanationDetail recordId={recordId} />
    </SidePanel>
  );
}

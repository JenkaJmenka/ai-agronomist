"use client";

import { type CSSProperties, useRef } from "react";

import { ExplanationDetail } from "@/features/anomalies/components/ExplanationDetail";
import { useFocusTrap } from "@/features/anomalies/hooks/useFocusTrap";
import { usePanelTop } from "@/features/anomalies/hooks/usePanelTop";

/**
 * Full-screen sheet below `md`; from `md` up a popover card that slides down
 * over the right side of the page without moving the list (no layout shift).
 * It starts below the page's controls row so the view tabs stay clickable. Focus is trapped; Esc and the close button close it.
 */
export function ExplanationPanel({
  recordId,
  onClose,
}: {
  readonly recordId: string;
  readonly onClose: () => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  useFocusTrap(ref, onClose);
  const panelTop = usePanelTop();

  return (
    <div
      ref={ref}
      role="dialog"
      aria-modal="true"
      aria-labelledby="explanation-title"
      tabIndex={-1}
      data-testid="explanation-panel"
      style={{ "--explanation-panel-top": `${panelTop}px` } as CSSProperties}
      className="fixed inset-0 z-50 flex flex-col overflow-hidden border-border bg-bg-elevated explanation-popover md:top-(--explanation-panel-top) md:right-4 md:bottom-auto md:left-auto md:max-h-[calc(100vh-var(--explanation-panel-top)-1rem)] md:w-[28rem] md:rounded-[var(--radius-card)] md:border md:shadow-xl"
    >
      <div className="flex items-center justify-between border-b border-border px-4 py-3">
        <h2 id="explanation-title" className="text-base font-semibold">
          Why did this happen?
        </h2>
        <button
          type="button"
          data-testid="explanation-close"
          onClick={onClose}
          className="rounded-[var(--radius-control)] border border-border px-2 py-0.5 text-sm text-text-muted hover:border-accent hover:text-accent"
        >
          Close
        </button>
      </div>
      <div className="flex-1 overflow-y-auto px-4 py-3">
        <ExplanationDetail recordId={recordId} />
      </div>
    </div>
  );
}

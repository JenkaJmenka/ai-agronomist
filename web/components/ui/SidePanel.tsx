"use client";

import { type ReactNode, useRef } from "react";

import { useFocusTrap } from "@/lib/useFocusTrap";
import { useIsWide } from "@/lib/useIsWide";

interface SidePanelProps {
  readonly title: string;
  readonly titleId: string;
  readonly testId: string;
  readonly closeTestId: string;
  readonly onClose: () => void;
  readonly children: ReactNode;
}

/**
 * The one right-hand detail panel of the operator UI (anomaly explanation,
 * sensor edit, ...). Full-screen below `md`; from `md` up it is pinned to the
 * right edge and always takes the full viewport height (top to bottom), so it
 * never grows or moves with the page scroll. Its body scrolls on its own.
 * From `md` up it overlaps the page: the page layout and table widths do not
 * change when it opens. Below `md` it is modal (focus trapped, `aria-modal`);
 * from `md` up it is non-modal, so the uncovered part of the page stays usable.
 * Esc and the close button always close it.
 * Every page uses this component so the behaviour stays identical.
 */
export function SidePanel({
  title,
  titleId,
  testId,
  closeTestId,
  onClose,
  children,
}: SidePanelProps) {
  const ref = useRef<HTMLDivElement>(null);
  // Modal only as the full-screen sheet; from md up the page beside it stays usable.
  const isWide = useIsWide();
  useFocusTrap(ref, onClose, !isWide);

  return (
    <div
      ref={ref}
      role="dialog"
      aria-modal={isWide ? undefined : true}
      aria-labelledby={titleId}
      tabIndex={-1}
      data-testid={testId}
      className="side-panel fixed inset-0 z-50 flex h-dvh flex-col overflow-hidden border-border bg-bg-elevated md:left-auto md:w-[20rem] md:border-l md:shadow-xl lg:w-[28rem]"
    >
      <div className="flex items-center justify-between gap-2 border-b border-border px-4 py-3">
        <h2 id={titleId} className="text-base font-semibold">
          {title}
        </h2>
        <button
          type="button"
          data-testid={closeTestId}
          onClick={onClose}
          className="rounded-[var(--radius-control)] border border-border px-2 py-0.5 text-sm text-text-muted hover:border-accent hover:text-accent"
        >
          Close
        </button>
      </div>
      <div className="flex-1 space-y-4 overflow-y-auto overscroll-contain px-4 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]">
        {children}
      </div>
    </div>
  );
}

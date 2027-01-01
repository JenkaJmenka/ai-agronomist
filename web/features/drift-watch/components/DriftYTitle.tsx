import type { ReactNode } from "react";

import {
  LABEL_OFFSET_PX,
  type PlotRect,
  Y_TITLE_GAP_PX,
  Y_TITLE_LINE_PX,
} from "@/features/drift-watch/lib/plotGeometry";

interface DriftYTitleProps {
  /** The plot rectangle; nothing is drawn before the first draw. */
  readonly rect: PlotRect | null;
  readonly children: ReactNode;
}

/**
 * The y axis title as horizontal text above the axis column (ADR-117 A5): right-aligned with the
 * tick values, its bottom edge Y_TITLE_GAP_PX above the plot so it never touches the top value.
 */
export function DriftYTitle({ rect, children }: DriftYTitleProps) {
  if (!rect) return null;
  return (
    <span
      data-testid="y-title"
      className="pointer-events-none absolute whitespace-nowrap text-right text-xs text-text-muted"
      style={{
        left: 0,
        width: Math.max(0, rect.left - LABEL_OFFSET_PX),
        top: rect.top - Y_TITLE_GAP_PX - Y_TITLE_LINE_PX,
        lineHeight: `${Y_TITLE_LINE_PX}px`,
      }}
    >
      {children}
    </span>
  );
}

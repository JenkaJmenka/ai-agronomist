import {
  LABEL_OFFSET_PX,
  PLOT_RIGHT_PX,
  type PlotRect,
} from "@/features/drift-watch/lib/plotGeometry";

interface DriftGutterLabelProps {
  readonly text: string;
  readonly seriesIdx: number;
  /** A CSS colour token, e.g. "var(--chart-1)". */
  readonly color: string;
  /** Container y of the label's centre. */
  readonly top: number;
  /** The plot rectangle; null before the first draw. */
  readonly rect: PlotRect | null;
  readonly className?: string;
}

/**
 * A line's label in the gutter right of the plot (ADR-117 A4), at the height of the line's last
 * value; cut with an ellipsis when longer than the gutter, the full text as tooltip. Before the
 * first draw it waits at the container's right edge.
 */
export function DriftGutterLabel({
  text,
  seriesIdx,
  color,
  top,
  rect,
  className = "",
}: DriftGutterLabelProps) {
  return (
    <span
      data-testid="line-label"
      data-series={seriesIdx}
      title={text}
      className={`pointer-events-none absolute overflow-hidden text-ellipsis whitespace-nowrap text-xs ${className}`}
      style={{
        color,
        top,
        maxWidth: PLOT_RIGHT_PX - 2 * LABEL_OFFSET_PX,
        transform: "translateY(-50%)",
        ...(rect ? { left: rect.left + rect.width + LABEL_OFFSET_PX } : { right: 12 }),
      }}
    >
      {text}
    </span>
  );
}

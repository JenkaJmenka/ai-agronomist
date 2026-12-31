import { Skeleton } from "@/components/ui/Skeleton";
import { PLOT_LEFT_PX, PLOT_RIGHT_PX } from "@/features/drift-watch/lib/plotGeometry";

interface DriftYearStripPendingProps {
  /** Message of a failed year request; null while the year is still loading. */
  readonly error: string | null;
}

/**
 * The year strip's place while the year is not there (ADR-117 L2): a skeleton of the strip's
 * height while it loads, an alert when the request failed. Neither can be dragged.
 */
export function DriftYearStripPending({ error }: DriftYearStripPendingProps) {
  return (
    <div className="flex flex-col gap-1">
      <div className="text-xs text-text-muted" style={{ paddingLeft: PLOT_LEFT_PX }}>
        Full year
      </div>
      <div style={{ paddingLeft: PLOT_LEFT_PX, paddingRight: PLOT_RIGHT_PX }}>
        {error ? (
          <p
            role="alert"
            data-testid="year-strip-error"
            className="flex h-12 items-center text-sm text-sev-critical"
          >
            Could not load the full year: {error}
          </p>
        ) : (
          <div data-testid="year-strip-loading">
            <Skeleton className="h-12 w-full" />
          </div>
        )}
      </div>
    </div>
  );
}

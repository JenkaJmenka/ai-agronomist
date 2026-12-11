import type { ReactNode } from "react";

import { Skeleton } from "@/components/ui/Skeleton";

interface SectionStateProps {
  readonly isLoading: boolean;
  readonly error: Error | null;
  /** What failed to load, e.g. "channels". */
  readonly what: string;
  readonly isEmpty: boolean;
  readonly emptyText: string;
  /** Test-id prefix: `{testId}-loading`, `{testId}-error`, `{testId}-empty`. */
  readonly testId: string;
  readonly children: ReactNode;
}

/** Loading, error and explicit empty state around a data section; renders `children` otherwise. */
export function SectionState({
  isLoading,
  error,
  what,
  isEmpty,
  emptyText,
  testId,
  children,
}: SectionStateProps) {
  if (error) {
    return (
      <p
        role="alert"
        data-testid={`${testId}-error`}
        className="py-4 text-center text-sm text-sev-critical"
      >
        Could not load {what}: {error.message}
      </p>
    );
  }
  if (isLoading) {
    return (
      <div className="space-y-3" data-testid={`${testId}-loading`}>
        <Skeleton className="h-8 w-full" />
        <Skeleton className="h-8 w-full" />
      </div>
    );
  }
  if (isEmpty) {
    return (
      <p data-testid={`${testId}-empty`} className="py-6 text-center text-sm text-text-muted">
        {emptyText}
      </p>
    );
  }
  return <>{children}</>;
}

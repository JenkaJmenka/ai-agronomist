import type { DriftDeepLinkState } from "@/features/drift-watch/hooks/useDriftDeepLink";

/**
 * Short note when a deep link names an episode the page cannot show. The
 * page still renders in full; only the highlight is skipped.
 */
export function DriftLinkNote({ status }: { readonly status: DriftDeepLinkState["status"] }) {
  if (status !== "missing" && status !== "error") return null;
  return (
    <p
      role="status"
      className="rounded-[var(--radius-card)] border border-border bg-bg-sidebar px-4 py-2 text-sm text-text-muted"
      data-testid="drift-link-note"
    >
      {status === "missing"
        ? "The linked drift episode was not found. A recalculation may have removed it. All inputs and episodes are shown below."
        : "Could not look up the linked drift episode. All inputs and episodes are shown below."}
    </p>
  );
}

import type { DriftInfoItem } from "@/features/anomalies/api/episodes";
import { DriftInfoCard } from "@/features/anomalies/components/DriftInfoCard";

interface DriftInfoSectionProps {
  readonly items: DriftInfoItem[];
}

/**
 * Collapsible section for drift information items (ADR-013 §6).
 *
 * These items are NOT alerts and must never affect alert counters or badges.
 * The section is placed below the anomaly episode list in EpisodeTable.
 * Placing them in a separate section (rather than interleaved with alerts) is
 * the deliberate choice: operators scanning for active anomaly alerts can
 * collapse or skip the section entirely; the heading makes the non-alert
 * nature explicit without requiring any in-row disambiguation.
 *
 * The section is hidden when items is empty so it never occupies space
 * in windows that have no drift info items.
 */
export function DriftInfoSection({ items }: DriftInfoSectionProps) {
  if (items.length === 0) return null;

  return (
    <details
      className="rounded-[var(--radius-card)] border border-border bg-bg-elevated"
      data-testid="drift-info-section"
    >
      <summary
        className="flex cursor-pointer list-none items-center gap-2 px-4 py-3 text-sm font-medium hover:bg-bg-sidebar [&::-webkit-details-marker]:hidden"
        data-testid="drift-info-section-summary"
      >
        <span>Drift information (not alerts)</span>
        <span
          className="inline-flex items-center rounded px-1.5 py-0.5 text-xs font-medium bg-bg-sidebar text-text-muted tabular-nums"
          data-testid="drift-info-count"
        >
          {items.length}
        </span>
      </summary>
      <div className="space-y-3 border-t border-border px-4 py-3">
        {items.map((item) => (
          <DriftInfoCard key={item.input_id} item={item} />
        ))}
      </div>
    </details>
  );
}

"use client";

import { useState } from "react";

import { Chip } from "@/components/ui/Chip";
import type { ReviewQueueItem, VerdictInput } from "@/features/feedback/api/feedback";
import { AiReviewPanel } from "@/features/feedback/components/AiReviewPanel";
import { EpisodeQueueRow } from "@/features/feedback/components/EpisodeQueueRow";
import { VerdictForm } from "@/features/feedback/components/VerdictForm";
import { FAULT_LABELS, getSeverity } from "@/lib/severity";

const VERDICT_THRESHOLD_HINT = 0.15;

interface ReviewQueueProps {
  readonly items: ReviewQueueItem[];
  /** Uncapped number of open items; larger than items.length when the server capped the list. */
  readonly openCount: number;
  readonly onSubmit: (input: Omit<VerdictInput, "tenant">) => void;
  readonly isSubmitting: boolean;
}

function describeIncident(incident: ReviewQueueItem): string {
  const details = incident.root_cause_details ?? {};
  const summary = details.hint_summary || details.reasoning;
  if (summary) return summary.slice(0, 120);
  const sensors = (details.affected_sensors ?? []).join(", ");
  const pattern = details.pattern_type || incident.root_cause || "";
  if (pattern && sensors) return `${pattern.replaceAll("_", " ")} on ${sensors}`;
  return "—";
}

function selectionKey(item: ReviewQueueItem): string {
  return `${item.kind}:${item.id}`;
}

/** Open incidents and upload episodes, in server order, with a verdict form per row. */
export function ReviewQueue({ items, openCount, onSubmit, isSubmitting }: ReviewQueueProps) {
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  // At most one AI review panel on the page; opening another row replaces it (ADR-085 §6).
  const [aiReviewId, setAiReviewId] = useState<string | null>(null);
  // The panel closes when its episode leaves the queue. The state is cleared, not just hidden,
  // so a row that comes back does not reopen it (guarded reset during render).
  if (
    aiReviewId !== null &&
    !items.some((item) => item.kind === "episode" && item.id === aiReviewId)
  ) {
    setAiReviewId(null);
  }

  if (items.length === 0) {
    return (
      <p className="py-8 text-center text-sm text-text-muted">
        No open incidents or episodes to review. Episodes come from uploaded data and incidents from
        live monitoring.
      </p>
    );
  }

  const toggle = (key: string, isSelected: boolean) => setSelectedKey(isSelected ? null : key);

  return (
    <div className="space-y-3">
      {openCount > items.length ? (
        <p className="text-sm text-text-muted tabular-nums" data-testid="review-queue-total">
          Showing {items.length} of {openCount} open
        </p>
      ) : null}
      <ul className="space-y-3" data-testid="review-queue">
        {items.map((item) => {
          const key = selectionKey(item);
          const isSelected = selectedKey === key;
          const form = (
            <VerdictForm
              itemId={item.id}
              kind={item.kind}
              onSubmit={onSubmit}
              isSubmitting={isSubmitting}
            />
          );
          if (item.kind === "episode") {
            return (
              <EpisodeQueueRow
                key={key}
                item={item}
                isSelected={isSelected}
                onToggle={() => toggle(key, isSelected)}
                onOpenAiReview={() => setAiReviewId(item.id)}
              >
                {form}
              </EpisodeQueueRow>
            );
          }
          const score = item.anomaly_score ?? 0;
          return (
            <li
              key={key}
              data-testid={`incident-${item.id}`}
              className="rounded-[var(--radius-card)] border border-border bg-bg-elevated p-4"
            >
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <p className="text-sm">
                    <span className="tabular-nums">
                      {(item.detected_at ?? "").replace("T", " ").slice(0, 19) || "—"}
                    </span>{" "}
                    <Chip severity={getSeverity({ score, threshold: VERDICT_THRESHOLD_HINT })}>
                      {score.toFixed(3)}
                    </Chip>{" "}
                    {item.fault_type ? (
                      <span className="text-text-muted">
                        {FAULT_LABELS[item.fault_type] ?? item.fault_type}
                      </span>
                    ) : null}
                  </p>
                  <p className="mt-1 text-sm text-text-muted">{describeIncident(item)}</p>
                </div>
                <button
                  type="button"
                  onClick={() => toggle(key, isSelected)}
                  aria-expanded={isSelected}
                  data-testid={`label-${item.id}`}
                  className="rounded-[var(--radius-control)] border border-border px-3 py-1.5 text-sm hover:border-accent"
                >
                  {isSelected ? "Close" : "Label incident"}
                </button>
              </div>
              {isSelected ? <div className="mt-3 border-t border-border pt-3">{form}</div> : null}
            </li>
          );
        })}
      </ul>
      {aiReviewId ? (
        <AiReviewPanel key={aiReviewId} recordId={aiReviewId} onClose={() => setAiReviewId(null)} />
      ) : null}
    </div>
  );
}

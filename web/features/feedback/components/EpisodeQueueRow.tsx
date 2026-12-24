"use client";

import type { ReactNode } from "react";

import { Chip } from "@/components/ui/Chip";
import { ExplanationLine } from "@/features/anomalies/components/ExplanationLine";
import { MonitoringJumpLink } from "@/features/anomalies/components/MonitoringJumpLink";
import type { ReviewQueueItem } from "@/features/feedback/api/feedback";
import { FAULT_LABELS, resolveRowSeverity, type Severity } from "@/lib/severity";

const VERDICT_THRESHOLD_HINT = 0.15;

interface EpisodeQueueRowProps {
  readonly item: ReviewQueueItem;
  readonly isSelected: boolean;
  readonly onToggle: () => void;
  /** Opens the AI review side panel for this episode. The row itself shows no AI verdict (ADR-085 D8). */
  readonly onOpenAiReview: () => void;
  /** The verdict form, rendered under the row while it is selected. */
  readonly children?: ReactNode;
}

function formatTs(ts: string | null | undefined): string {
  return (ts ?? "").replace("T", " ").slice(0, 19);
}

/** The server's severity when it sent one; else from the score; else unclassified. */
function episodeSeverity(item: ReviewQueueItem): Severity {
  if (item.severity == null && typeof item.anomaly_score !== "number") return "unclassified";
  return resolveRowSeverity({
    score: item.anomaly_score ?? 0,
    threshold: VERDICT_THRESHOLD_HINT,
    detectedSeverity: item.severity,
  });
}

/** One open upload episode in the review queue (ADR-040 §2.5, §2.7). */
export function EpisodeQueueRow({
  item,
  isSelected,
  onToggle,
  onOpenAiReview,
  children,
}: EpisodeQueueRowProps) {
  const start = formatTs(item.detected_at);
  const end = formatTs(item.end_ts);
  const faultLabel = item.fault_type ? (FAULT_LABELS[item.fault_type] ?? item.fault_type) : null;
  const label = faultLabel ?? item.detector ?? null;
  const severity = episodeSeverity(item);
  const affected = item.root_cause_details?.affected_sensors ?? [];
  const jumpChannels = affected.length > 0 ? affected : item.channel ? [item.channel] : [];

  return (
    <li
      data-testid={`episode-${item.id}`}
      className="rounded-[var(--radius-card)] border border-border bg-bg-elevated p-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="text-sm">
            <span className="tabular-nums">
              {start || "—"}
              {end && end !== start ? ` → ${end}` : ""}
            </span>{" "}
            {item.is_ongoing ? <Chip severity="unclassified">ongoing</Chip> : null}{" "}
            {item.channel ? <span>{item.channel.replaceAll("_", " ")}</span> : null}{" "}
            {label ? <span className="text-text-muted">{label}</span> : null}{" "}
            <Chip severity={severity}>{item.severity ?? severity}</Chip>{" "}
            {typeof item.anomaly_score === "number" ? (
              <span data-testid={`score-${item.id}`}>
                <Chip severity={severity}>{item.anomaly_score.toFixed(3)}</Chip>
              </span>
            ) : null}
          </p>
          <ExplanationLine
            episode={{
              record_id: item.id,
              explanation_status: item.explanation_status,
              likely_cause_label: item.likely_cause_label,
              explanation_confidence: item.explanation_confidence,
            }}
          />
        </div>
        <div className="flex items-center gap-2">
          <span data-testid={`monitoring-link-${item.id}`}>
            <MonitoringJumpLink
              timestamp={item.detected_at}
              channels={jumpChannels}
              episode={{
                start_ts: item.detected_at,
                end_ts: item.end_ts ?? item.detected_at,
                record_id: item.id,
              }}
            />
          </span>
          <button
            type="button"
            onClick={onOpenAiReview}
            data-testid={`ai-review-open-${item.id}`}
            className="rounded-[var(--radius-control)] border border-border px-3 py-1.5 text-sm hover:border-accent"
          >
            AI review
          </button>
          <button
            type="button"
            onClick={onToggle}
            aria-expanded={isSelected}
            data-testid={`label-${item.id}`}
            className="rounded-[var(--radius-control)] border border-border px-3 py-1.5 text-sm hover:border-accent"
          >
            {isSelected ? "Close" : "Label episode"}
          </button>
        </div>
      </div>
      {isSelected && children ? (
        <div className="mt-3 border-t border-border pt-3">{children}</div>
      ) : null}
    </li>
  );
}

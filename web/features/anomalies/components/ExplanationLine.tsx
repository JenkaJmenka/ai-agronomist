import { Chip } from "@/components/ui/Chip";
import type { AnomalyEpisode } from "@/features/anomalies/api/episodes";

/** One line under the episode summary: the likely cause, or why there is none (ADR-018 §8). */
export function ExplanationLine({
  episode,
  onOpen,
}: {
  readonly episode: Pick<
    AnomalyEpisode,
    "record_id" | "explanation_status" | "likely_cause_label" | "explanation_confidence"
  >;
  /** Opens the detail. Absent → the line is static text. */
  readonly onOpen?: (recordId: string) => void;
}) {
  const status = episode.explanation_status;
  if (!status) return null;

  const content =
    status === "explained" ? (
      <>
        <span className="font-medium text-text">
          {episode.likely_cause_label ?? "Likely cause found"}
        </span>
        {episode.explanation_confidence ? (
          <Chip severity="unclassified">{episode.explanation_confidence}</Chip>
        ) : null}
      </>
    ) : status === "pending" ? (
      <span>Explanation pending</span>
    ) : (
      <span>Cause unknown</span>
    );

  const recordId = episode.record_id;
  const className = "mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-text-muted";
  if (!onOpen || !recordId) {
    return (
      <div className={className} data-testid="explanation-line" data-status={status}>
        {content}
      </div>
    );
  }
  return (
    <button
      type="button"
      data-testid="explanation-line"
      data-status={status}
      title="Open the AI conclusion for this episode"
      onClick={(event) => {
        // A click in <summary> toggles the disclosure; this is a separate act.
        event.preventDefault();
        event.stopPropagation();
        onOpen(recordId);
      }}
      className={`${className} w-fit rounded-[var(--radius-control)] border border-border bg-bg px-2 py-1 text-left hover:border-accent hover:text-accent`}
    >
      <span className="font-medium uppercase tracking-wide text-[10px]">AI conclusion</span>
      {content}
      <span data-testid="explanation-open-hint" className="font-medium text-accent">
        View details ›
      </span>
    </button>
  );
}

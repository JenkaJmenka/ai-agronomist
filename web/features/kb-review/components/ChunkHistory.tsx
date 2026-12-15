import type { KbChunkEvent } from "@/features/kb-review/api/kbReview";

interface ChunkHistoryProps {
  readonly history: readonly KbChunkEvent[];
}

/** The decisions on a chunk, newest first. */
export function ChunkHistory({ history }: ChunkHistoryProps) {
  if (history.length === 0) {
    return (
      <p className="text-sm text-text-muted" data-testid="kb-history-empty">
        No decisions yet
      </p>
    );
  }
  const sorted = [...history].sort((a, b) => {
    const ta = Date.parse(a.created_at);
    const tb = Date.parse(b.created_at);
    if (!Number.isNaN(ta) && !Number.isNaN(tb) && ta !== tb) return tb - ta;
    return b.created_at.localeCompare(a.created_at);
  });
  return (
    <ol className="space-y-2" data-testid="kb-history">
      {sorted.map((event) => (
        <li
          key={`${event.created_at}|${event.action}|${event.reviewer_id ?? ""}|${event.text_hash ?? ""}`}
          className="rounded-[var(--radius-control)] border border-border p-2 text-sm"
          data-testid="kb-history-event"
        >
          <p>
            <span className="font-medium">{event.action}</span>
            {event.new_status ? (
              <span className="text-text-muted">
                {" "}
                ({event.previous_status ?? "—"} → {event.new_status})
              </span>
            ) : null}{" "}
            · {event.reviewer_id ?? "—"} ·{" "}
            <span className="tabular-nums">{event.created_at.replace("T", " ").slice(0, 19)}</span>
          </p>
          {event.note ? (
            <p className="mt-1 whitespace-pre-wrap break-words text-text-muted">{event.note}</p>
          ) : null}
        </li>
      ))}
    </ol>
  );
}

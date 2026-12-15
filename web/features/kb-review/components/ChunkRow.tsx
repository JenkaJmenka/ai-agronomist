"use client";

import { Chip } from "@/components/ui/Chip";
import type { KbChunkSummary } from "@/features/kb-review/api/kbReview";
import { reviewStatusSeverity, scopeLabel } from "@/features/kb-review/lib/labels";

interface ChunkRowProps {
  readonly chunk: KbChunkSummary;
  readonly isOpen: boolean;
  readonly onOpen: () => void;
}

/** One list row; a click opens the chunk in the reading pane. */
export function ChunkRow({ chunk, isOpen, onOpen }: ChunkRowProps) {
  return (
    <li data-testid={`kb-chunk-${chunk.id}`}>
      <button
        type="button"
        onClick={onOpen}
        aria-current={isOpen ? "true" : undefined}
        className={`block w-full rounded-[var(--radius-card)] border bg-bg-elevated p-3 text-left hover:border-accent ${
          isOpen ? "border-accent" : "border-border"
        }`}
      >
        <p className="text-sm font-medium">{chunk.title}</p>
        <p className="mt-0.5 text-xs text-text-muted">
          <span className="font-mono">{chunk.chunk_id}</span> · {chunk.collection} ·{" "}
          {scopeLabel(chunk.scope, chunk.greenhouse_id)}
        </p>
        <div className="mt-2 flex flex-wrap gap-1.5">
          <Chip severity={reviewStatusSeverity(chunk.review_status)}>{chunk.review_status}</Chip>
          {chunk.licence_status === "unchecked" ? (
            <Chip severity="urgent">Licence not checked</Chip>
          ) : null}
          {chunk.stale_review ? <Chip severity="critical">Text changed after review</Chip> : null}
        </div>
      </button>
    </li>
  );
}

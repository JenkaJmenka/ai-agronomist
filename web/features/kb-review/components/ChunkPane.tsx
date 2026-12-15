"use client";

import { Skeleton } from "@/components/ui/Skeleton";
import { ChunkDetail } from "@/features/kb-review/components/ChunkDetail";
import { DecisionActions } from "@/features/kb-review/components/DecisionActions";
import { useKbChunk } from "@/features/kb-review/hooks/useKbChunk";
import {
  describeDecisionError,
  describeDecisionResult,
  statusOfError,
} from "@/features/kb-review/lib/labels";

interface ChunkPaneProps {
  readonly tenant: string;
  readonly id: string;
}

/**
 * The open chunk: fetches it, renders it, and records a decision on it.
 * The decision carries the text_hash of the response that rendered the pane.
 */
export function ChunkPane({ tenant, id }: ChunkPaneProps) {
  const { query, mutation } = useKbChunk(tenant, id);

  if (query.isPending) {
    return (
      <div className="space-y-3" data-testid="kb-chunk-loading">
        <Skeleton className="h-6 w-2/3" />
        <Skeleton className="h-40 w-full" />
        <Skeleton className="h-24 w-full" />
      </div>
    );
  }
  if (query.isError) {
    const status = statusOfError(query.error);
    return (
      <p role="alert" className="py-4 text-sm text-sev-critical" data-testid="kb-chunk-error">
        {status === 404
          ? "This chunk does not exist or is not visible to you."
          : `Could not load the chunk (HTTP ${status ?? "error"}): ${query.error.message}`}
      </p>
    );
  }

  const { chunk, history } = query.data;
  const failure = mutation.error ? describeDecisionError(mutation.error) : null;

  return (
    <ChunkDetail chunk={chunk} history={history}>
      <DecisionActions
        textHash={chunk.text_hash}
        isBusy={mutation.isPending || query.isFetching}
        onDecide={(request) => mutation.mutate(request)}
      />
      {mutation.data ? (
        <p role="status" className="text-sm text-sev-normal" data-testid="kb-decision-result">
          {describeDecisionResult(mutation.data)}
        </p>
      ) : null}
      {failure ? (
        <p
          role="alert"
          className={`text-sm ${failure.isConflict ? "text-sev-warning" : "text-sev-critical"}`}
          data-testid="kb-decision-error"
        >
          {failure.text}
        </p>
      ) : null}
    </ChunkDetail>
  );
}

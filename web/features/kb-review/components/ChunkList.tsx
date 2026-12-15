"use client";

import { Skeleton } from "@/components/ui/Skeleton";
import { TablePagination } from "@/components/ui/TablePagination";
import type { KbChunkList } from "@/features/kb-review/api/kbReview";
import { ChunkRow } from "@/features/kb-review/components/ChunkRow";

interface ChunkListProps {
  readonly data: KbChunkList | undefined;
  readonly isLoading: boolean;
  readonly error: Error | null;
  readonly openId: string | null;
  readonly onOpen: (id: string) => void;
  /** 1-based page. */
  readonly page: number;
  readonly pageSize: number;
  readonly onPage: (page: number) => void;
}

/** The chunk list with its loading, error and empty states and paging. */
export function ChunkList({
  data,
  isLoading,
  error,
  openId,
  onOpen,
  page,
  pageSize,
  onPage,
}: ChunkListProps) {
  if (isLoading) {
    return (
      <div className="space-y-2" data-testid="kb-list-loading">
        <Skeleton className="h-16 w-full" />
        <Skeleton className="h-16 w-full" />
        <Skeleton className="h-16 w-full" />
      </div>
    );
  }
  if (error) {
    return (
      <p
        role="alert"
        className="py-4 text-center text-sm text-sev-critical"
        data-testid="kb-list-error"
      >
        Could not load the chunks: {error.message}
      </p>
    );
  }
  if (!data || data.items.length === 0) {
    return (
      <p className="py-8 text-center text-sm text-text-muted" data-testid="kb-list-empty">
        No chunks match these filters.
      </p>
    );
  }

  const pageCount = Math.max(1, Math.ceil(data.total / pageSize));
  return (
    <div className="space-y-3">
      <p className="text-sm text-text-muted tabular-nums" data-testid="kb-chunk-total">
        {data.items.length} of {data.total}
      </p>
      <ul className="space-y-2" data-testid="kb-chunk-list">
        {data.items.map((chunk) => (
          <ChunkRow
            key={chunk.id}
            chunk={chunk}
            isOpen={chunk.id === openId}
            onOpen={() => onOpen(chunk.id)}
          />
        ))}
      </ul>
      <TablePagination
        pageIndex={page - 1}
        pageCount={pageCount}
        totalRows={data.total}
        pageSize={pageSize}
        onPageChange={(index) => onPage(index + 1)}
        label="chunks"
      />
    </div>
  );
}

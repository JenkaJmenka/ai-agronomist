"use client";

import { Suspense } from "react";

import { Card } from "@/components/ui/Card";
import { Skeleton } from "@/components/ui/Skeleton";
import { ChunkList } from "@/features/kb-review/components/ChunkList";
import { ChunkPane } from "@/features/kb-review/components/ChunkPane";
import { KbFilters } from "@/features/kb-review/components/KbFilters";
import { useKbChunks } from "@/features/kb-review/hooks/useKbChunks";
import {
  KB_PAGE_SIZE,
  toQueryFilters,
  useKbReviewFilters,
} from "@/features/kb-review/hooks/useKbReviewFilters";
import { statusOfError } from "@/features/kb-review/lib/labels";
import { useScope } from "@/lib/useScope";

function Heading({ tenant }: { tenant: string }) {
  return (
    <div>
      <h1 className="text-2xl font-bold">Knowledge-base review</h1>
      <p className="text-sm text-text-muted">
        {tenant} · read each chunk with its source and licence, then approve or reject it
      </p>
    </div>
  );
}

function KbReviewBody() {
  const { tenant } = useScope();
  const filters = useKbReviewFilters();
  const list = useKbChunks({
    tenant,
    ...toQueryFilters(filters),
    limit: KB_PAGE_SIZE,
    offset: (filters.page - 1) * KB_PAGE_SIZE,
  });

  const listStatus = statusOfError(list.error);
  if (listStatus === 403) {
    // A person without the reviewer role: one sentence, no list, no pane.
    return (
      <div className="mx-auto max-w-6xl space-y-6">
        <Heading tenant={tenant} />
        <Card>
          <p className="py-4 text-center text-sm" data-testid="kb-not-reviewer">
            This page is for knowledge-base reviewers. Your account does not have that role.
          </p>
        </Card>
      </div>
    );
  }
  if (listStatus === 503) {
    return (
      <div className="mx-auto max-w-6xl space-y-6">
        <Heading tenant={tenant} />
        <Card>
          <p className="py-4 text-center text-sm" data-testid="kb-not-configured">
            Knowledge-base review is not configured yet.
          </p>
        </Card>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <Heading tenant={tenant} />
      <KbFilters
        status={filters.status}
        collection={filters.collection}
        licence={filters.licence}
        onStatus={filters.setStatus}
        onCollection={filters.setCollection}
        onLicence={filters.setLicence}
      />
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Chunks">
          <ChunkList
            data={list.data}
            isLoading={list.isPending}
            error={list.error}
            openId={filters.chunk}
            onOpen={filters.setChunk}
            page={filters.page}
            pageSize={KB_PAGE_SIZE}
            onPage={filters.setPage}
          />
        </Card>
        <Card title="Chunk">
          {list.isPending ? (
            // The pane waits for the list: a 403 from the list must show no chunk text.
            <Skeleton className="h-40 w-full" />
          ) : filters.chunk ? (
            <ChunkPane key={`${tenant}:${filters.chunk}`} tenant={tenant} id={filters.chunk} />
          ) : (
            <p className="py-8 text-center text-sm text-text-muted" data-testid="kb-no-selection">
              Select a chunk to read it.
            </p>
          )}
        </Card>
      </div>
    </div>
  );
}

export function KbReviewView() {
  return (
    <Suspense
      fallback={
        <div className="mx-auto max-w-6xl space-y-4">
          <Skeleton className="h-8 w-64" />
          <Skeleton className="h-24 w-full" />
        </div>
      }
    >
      <KbReviewBody />
    </Suspense>
  );
}

import type { ReactNode } from "react";

import { Chip } from "@/components/ui/Chip";
import type { KbChunk, KbChunkEvent } from "@/features/kb-review/api/kbReview";
import { ChunkHistory } from "@/features/kb-review/components/ChunkHistory";
import { orAny, reviewStatusSeverity, scopeLabel } from "@/features/kb-review/lib/labels";

interface ChunkDetailProps {
  readonly chunk: KbChunk;
  readonly history: readonly KbChunkEvent[];
  /** The decision actions and their outcome, rendered under the review state. */
  readonly children?: ReactNode;
}

function Field({ label, value, testId }: { label: string; value: ReactNode; testId?: string }) {
  return (
    <div>
      <dt className="text-xs font-semibold uppercase tracking-wide text-text-muted">{label}</dt>
      <dd className="mt-0.5 break-words text-sm" data-testid={testId}>
        {value}
      </dd>
    </div>
  );
}

/**
 * The reading pane of one chunk. The body is rendered as plain text with its
 * line breaks kept — never as HTML and never through a Markdown renderer:
 * a reviewer signs exactly the characters stored.
 */
export function ChunkDetail({ chunk, history, children }: ChunkDetailProps) {
  return (
    <article className="space-y-4" data-testid="kb-chunk-detail">
      <header>
        <h2 className="text-lg font-semibold">{chunk.title}</h2>
        <p className="mt-0.5 text-xs text-text-muted">
          <span className="font-mono">{chunk.chunk_id}</span> · {chunk.collection} ·{" "}
          {scopeLabel(chunk.scope, chunk.greenhouse_id)}
        </p>
      </header>

      {chunk.licence_status === "unchecked" ? (
        <p
          role="alert"
          className="rounded-[var(--radius-control)] border border-sev-urgent/40 bg-sev-urgent/5 p-3 text-sm font-medium text-sev-urgent"
          data-testid="kb-licence-warning"
        >
          Licence not checked. Not for customer use.
        </p>
      ) : null}
      {chunk.stale_review ? (
        <p
          className="rounded-[var(--radius-control)] border border-sev-critical/40 bg-sev-critical/5 p-3 text-sm text-sev-critical"
          data-testid="kb-stale-review"
        >
          Text changed after review
        </p>
      ) : null}

      <div
        className="whitespace-pre-wrap break-words rounded-[var(--radius-control)] border border-border bg-bg p-3 text-sm"
        data-testid="kb-chunk-body"
      >
        {chunk.body}
      </div>

      <dl className="grid grid-cols-2 gap-3">
        <Field label="Source" value={chunk.source} testId="kb-chunk-source" />
        <Field label="Licence" value={chunk.licence} testId="kb-chunk-licence" />
        <Field
          label="Licence status"
          value={chunk.licence_status}
          testId="kb-chunk-licence-status"
        />
        <Field label="Text origin" value={chunk.text_origin} />
        <Field label="Crop" value={orAny(chunk.crop)} testId="kb-chunk-crop" />
        <Field label="Stage" value={orAny(chunk.stage)} testId="kb-chunk-stage" />
        <Field label="Detector" value={orAny(chunk.detector)} testId="kb-chunk-detector" />
        <Field label="Sensor type" value={orAny(chunk.sensor_type)} testId="kb-chunk-sensor-type" />
        <Field label="Version" value={chunk.version} />
        <Field label="Language" value={chunk.language} />
      </dl>

      <section className="space-y-2">
        <h3 className="text-sm font-semibold uppercase tracking-wide text-text-muted">
          Review state
        </h3>
        <p className="text-sm" data-testid="kb-review-state">
          <Chip severity={reviewStatusSeverity(chunk.review_status)}>{chunk.review_status}</Chip>
          {chunk.reviewed_by ? <span> by {chunk.reviewed_by}</span> : null}
          {chunk.review_date ? (
            <span className="tabular-nums"> on {chunk.review_date.slice(0, 10)}</span>
          ) : null}
        </p>
        {children}
      </section>

      <section className="space-y-2">
        <h3 className="text-sm font-semibold uppercase tracking-wide text-text-muted">History</h3>
        <ChunkHistory history={history} />
      </section>
    </article>
  );
}

"use client";

import { Chip } from "@/components/ui/Chip";
import { Skeleton } from "@/components/ui/Skeleton";
import {
  type EpisodeExplanation,
  ExplanationHttpError,
} from "@/features/anomalies/api/explanation";
import { useEpisodeExplanation } from "@/features/anomalies/hooks/useEpisodeExplanation";
import { evidenceWords } from "@/features/anomalies/lib/evidenceWords";

function Section({
  title,
  testId,
  children,
}: {
  readonly title: string;
  readonly testId: string;
  readonly children: React.ReactNode;
}) {
  return (
    <section data-testid={testId} className="space-y-1.5">
      <h3 className="text-sm font-semibold">{title}</h3>
      {children}
    </section>
  );
}

function Hypotheses({
  explanation,
  words,
}: {
  readonly explanation: EpisodeExplanation;
  readonly words: ReadonlyMap<string, string>;
}) {
  const items = explanation.result?.hypotheses ?? [];
  if (items.length === 0) return null;
  const cite = (refs: readonly string[]) => refs.map((r) => words.get(r) ?? r).join("; ");
  return (
    <Section title="Hypotheses" testId="explanation-hypotheses">
      <ol className="space-y-2">
        {items.map((h, index) => (
          <li
            // biome-ignore lint/suspicious/noArrayIndexKey: duplicate text is legal; index disambiguates
            key={`${index}:${h.code ?? ""}|${h.label}`}
            className="rounded-[var(--radius-control)] border border-border p-2 text-sm"
          >
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium">
                {index + 1}. {h.label}
              </span>
              {h.confidence ? <Chip severity="unclassified">{h.confidence}</Chip> : null}
            </div>
            {h.supports.length > 0 ? (
              <p className="mt-1 text-xs text-text-muted">Supported by: {cite(h.supports)}</p>
            ) : null}
            {h.contradicts.length > 0 ? (
              <p className="mt-1 text-xs text-text-muted">Contradicted by: {cite(h.contradicts)}</p>
            ) : null}
          </li>
        ))}
      </ol>
    </Section>
  );
}

function Body({ explanation }: { readonly explanation: EpisodeExplanation }) {
  const words = evidenceWords(explanation.evidence);
  const result = explanation.result;
  const missing = result?.missing_data ?? [];
  const checks = result?.checks ?? [];
  const cited = new Set(
    (result?.hypotheses ?? []).flatMap((h) => [...h.supports, ...h.contradicts]),
  );
  const citedEvidence = [...cited].filter((ref) => words.has(ref));
  const isUnknown = explanation.status === "unknown" || explanation.status === "failed";
  const reason =
    explanation.status === "failed"
      ? "The explanation could not be generated."
      : (explanation.unknown_reason ?? result?.unknown_reason ?? "No reason was recorded.");

  if (explanation.status === "pending") {
    return (
      <p data-testid="explanation-pending" className="text-sm text-text-muted">
        Explanation pending. It will appear here once it has been generated.
      </p>
    );
  }

  return (
    <div className="space-y-4">
      {isUnknown ? (
        <Section title="Cause unknown" testId="explanation-unknown">
          <p className="text-sm text-text-muted">{reason}</p>
        </Section>
      ) : (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="font-medium">{explanation.likely_cause_label ?? "Likely cause"}</span>
          {explanation.confidence ? (
            <Chip severity="unclassified">{explanation.confidence}</Chip>
          ) : null}
        </div>
      )}
      <Hypotheses explanation={explanation} words={words} />
      {citedEvidence.length > 0 ? (
        <Section title="Evidence" testId="explanation-evidence">
          <ul className="list-disc space-y-1 pl-5 text-sm">
            {citedEvidence.map((ref) => (
              <li key={ref}>{words.get(ref)}</li>
            ))}
          </ul>
        </Section>
      ) : null}
      {missing.length > 0 ? (
        <Section title="Missing data" testId="explanation-missing">
          <ul className="list-disc space-y-1 pl-5 text-sm">
            {missing.map((m, index) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: duplicate text is legal; index disambiguates
              <li key={`${index}:${m.what}`}>
                {m.what}
                {m.why ? <span className="text-text-muted"> — {m.why}</span> : null}
              </li>
            ))}
          </ul>
        </Section>
      ) : null}
      {checks.length > 0 ? (
        <Section title="Suggested checks — not approved" testId="explanation-checks">
          <ul className="list-disc space-y-1 pl-5 text-sm">
            {checks.map((c, index) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: duplicate text is legal; index disambiguates
              <li key={`${index}:${c.step}`}>{c.step}</li>
            ))}
          </ul>
        </Section>
      ) : null}
    </div>
  );
}

/** Detail of one episode explanation: loading, error and empty states included. */
export function ExplanationDetail({ recordId }: { readonly recordId: string }) {
  const query = useEpisodeExplanation(recordId);

  if (query.isLoading) {
    return (
      <div data-testid="explanation-loading">
        <Skeleton className="h-40 w-full" />
      </div>
    );
  }
  if (query.isError) {
    return (
      <p role="alert" data-testid="explanation-error" className="text-sm text-sev-critical">
        {query.error instanceof ExplanationHttpError
          ? `Could not load the explanation (${query.error.message}).`
          : "Could not load the explanation."}
      </p>
    );
  }
  const explanation = query.data;
  if (!explanation) {
    return (
      <p data-testid="explanation-empty" className="text-sm text-text-muted">
        No explanation is stored for this episode.
      </p>
    );
  }
  const footer = [explanation.provider, explanation.model].filter(Boolean).join(" / ");
  return (
    <div className="space-y-4" data-testid="explanation-detail">
      <Body explanation={explanation} />
      <footer className="border-t border-border pt-2 text-xs text-text-muted">
        {footer ? <p data-testid="explanation-provider">{footer}</p> : null}
        <p>AI-generated from summaries of your data</p>
      </footer>
    </div>
  );
}

"use client";

import { useState } from "react";

import { Card } from "@/components/ui/Card";
import type { SiteChannel } from "@/features/coverage/api/coverage";
import type { MappingProposal, MappingRun } from "@/features/coverage/api/mapping";
import { MappingRunControl } from "@/features/coverage/components/MappingRunControl";
import { ProposalCard } from "@/features/coverage/components/ProposalCard";
import { useMappingRuns } from "@/features/coverage/hooks/useMappingRuns";
import { plainMappingError } from "@/features/coverage/lib/mapping-errors";

export const PENDING_TEXT = "Working on suggestions…";
export const NO_RUNS_TEXT =
  "No suggestions yet. Ask the AI for roles of the unclassified channels.";

interface MappingSectionProps {
  readonly tenant: string;
  readonly gh: string;
  readonly channels: readonly SiteChannel[] | undefined;
  readonly onEdit: (proposal: MappingProposal) => void;
}

function hasUnclassified(channels: readonly SiteChannel[] | undefined): boolean {
  return (channels ?? []).some((c) => c.role === "unclassified" || c.status === "unclassified");
}

/** Outcome of a finished newest run without proposals (failed, or unknown as a whole). */
function RunOutcome({ run }: { readonly run: MappingRun }) {
  if (run.status === "failed") {
    return (
      <p role="alert" className="text-sm text-sev-critical" data-testid="mapping-run-failed">
        The last request failed: {plainMappingError(run.error ?? "unknown error")}
      </p>
    );
  }
  if (run.proposals.length === 0) {
    return (
      <p className="text-sm text-text-muted" data-testid="mapping-run-empty">
        The AI could not give usable suggestions this time. Set the roles manually or try again.
      </p>
    );
  }
  return null;
}

/**
 * "AI role suggestions" (ADR-041 §5.1): rendered only when F2 is enabled and
 * there is something to do (an unclassified channel or a run to show). Nothing
 * renders while the first answer loads: a disabled installation must not flash it.
 */
export function MappingSection({ tenant, gh, channels, onEdit }: MappingSectionProps) {
  const runs = useMappingRuns(tenant, gh);
  const [operatorId, setOperatorId] = useState("");

  if (runs.isError) {
    return (
      <Card title="AI role suggestions">
        <p role="alert" className="text-sm text-sev-critical" data-testid="mapping-load-error">
          Could not load AI role suggestions: {plainMappingError(runs.error.message)}
        </p>
      </Card>
    );
  }
  if (runs.isPending) return null;
  const { enabled, runs: list } = runs.data;
  if (!enabled || (list.length === 0 && !hasUnclassified(channels))) return null;

  const newest = list[0];
  const pending = newest?.status === "pending";

  return (
    <div data-testid="mapping-section">
      <Card title="AI role suggestions">
        <div className="space-y-4">
          <MappingRunControl
            tenant={tenant}
            gh={gh}
            operatorId={operatorId}
            onOperatorChange={setOperatorId}
            isPending={pending}
          />
          {!newest ? (
            <p className="text-sm text-text-muted" data-testid="mapping-empty">
              {NO_RUNS_TEXT}
            </p>
          ) : pending ? (
            <p role="status" className="text-sm text-text-muted" data-testid="mapping-pending">
              {PENDING_TEXT}
            </p>
          ) : (
            <RunOutcome run={newest} />
          )}
          {newest && !pending && newest.proposals.length > 0 ? (
            <ul className="space-y-3" data-testid="mapping-proposals">
              {newest.proposals.map((p) => (
                <ProposalCard
                  key={p.id}
                  proposal={p}
                  run={newest}
                  channels={channels}
                  operatorId={operatorId}
                  tenant={tenant}
                  gh={gh}
                  onEdit={onEdit}
                />
              ))}
            </ul>
          ) : null}
        </div>
      </Card>
    </div>
  );
}

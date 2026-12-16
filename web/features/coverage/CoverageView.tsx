"use client";

import { Suspense, useState } from "react";

import { SIDE_PANEL_RESERVE_CLASS } from "@/components/ui/SidePanel";
import { Skeleton } from "@/components/ui/Skeleton";
import { ChannelEditSheet } from "@/features/coverage/components/ChannelEditSheet";
import { ChannelsSection } from "@/features/coverage/components/ChannelsSection";
import { DetectorsSection } from "@/features/coverage/components/DetectorsSection";
import { MappingSection } from "@/features/coverage/components/MappingSection";
import type { DescriptorSave } from "@/features/coverage/components/ProposalEditForm";
import { useChannels, useDetectors } from "@/features/coverage/hooks/useCoverage";
import { useDecideProposal, useMappingRuns } from "@/features/coverage/hooks/useMappingRuns";
import { useOpenChannel } from "@/features/coverage/hooks/useOpenChannel";
import { useOpenProposal } from "@/features/coverage/hooks/useOpenProposal";
import { useScope } from "@/lib/useScope";

/** Leaves room beside the side panel so the list stays usable. */
function CoverageBody() {
  const { tenant, gh } = useScope();
  const channels = useChannels(tenant, gh);
  const detectors = useDetectors(tenant, gh);
  const [openKey, setOpenKey] = useOpenChannel();
  const openChannel = channels.data?.find((c) => c.channel_key === openKey);
  // "Edit and confirm" / "Set manually": the sheet saves through the proposal, not the declaration.
  const runs = useMappingRuns(tenant, gh);
  const decide = useDecideProposal(tenant, gh);
  const [proposalId, setProposalId] = useOpenProposal();
  const editing = runs.data?.runs
    .flatMap((r) => r.proposals)
    .find(
      (p) =>
        p.id === proposalId &&
        p.channel_key === openKey &&
        (p.status === "proposed" || p.status === "unknown"),
    );
  const waitingForProposal = proposalId !== null && runs.isPending;
  const [operatorId, setOperatorId] = useState("");
  // A suggestion named in the URL that cannot be edited: say so, never fall back to the declaration form.
  let notice: string | undefined;
  if (proposalId !== null && !runs.isPending && !editing) {
    const named = runs.data?.runs.flatMap((r) => r.proposals).find((p) => p.id === proposalId);
    if (named && named.status !== "proposed" && named.status !== "unknown") {
      notice = "This suggestion was already decided. Open the channel from the list to edit it.";
    } else if (!runs.data) {
      notice = `Could not load this suggestion: ${runs.error?.message ?? "unknown error"}`;
    } else {
      notice = "This suggestion is no longer available. Open the channel from the list to edit it.";
    }
  }

  function openRow(key: string | null) {
    setProposalId(null);
    setOpenKey(key);
  }

  async function saveProposal(input: DescriptorSave) {
    if (!editing) return;
    await decide.mutateAsync({
      tenant,
      gh,
      proposal_id: editing.id,
      decision: "confirm",
      ...input,
    });
    openRow(null);
  }

  return (
    <div className={`mx-auto max-w-6xl space-y-6 ${openKey ? SIDE_PANEL_RESERVE_CLASS : ""}`}>
      <div>
        <h1 className="text-2xl font-bold">Sensors &amp; coverage</h1>
        <p className="mt-1 text-sm text-text-muted">
          The channels this greenhouse sends, the role each one plays, and the state of the per-site
          detectors. Open a channel to declare its role, return it to automatic, or confirm that a
          sensor was removed.
        </p>
      </div>

      <ChannelsSection
        channels={channels.data}
        isLoading={channels.isPending}
        error={channels.error}
        openKey={openKey}
        onOpen={openRow}
      />

      <MappingSection
        tenant={tenant}
        gh={gh}
        channels={channels.data}
        operatorId={operatorId}
        onOperatorChange={setOperatorId}
        onEdit={(p) => {
          setProposalId(p.id);
          setOpenKey(p.channel_key);
        }}
      />

      <DetectorsSection
        detectors={detectors.data}
        isLoading={detectors.isPending}
        error={detectors.error}
      />

      {openKey ? (
        <ChannelEditSheet
          key={editing ? `proposal-${editing.id}` : notice ? "notice" : "channel"}
          channelKey={openKey}
          channel={openChannel}
          channelsLoading={channels.isPending || waitingForProposal}
          tenant={tenant}
          gh={gh}
          onClose={() => openRow(null)}
          prefill={
            editing && editing.status === "proposed"
              ? {
                  role: editing.role ?? "unclassified",
                  quantity: editing.quantity ?? null,
                  unit: editing.unit ?? null,
                  location: editing.location ?? null,
                }
              : undefined
          }
          onSave={editing ? saveProposal : undefined}
          operatorId={operatorId}
          notice={notice}
        />
      ) : null}
    </div>
  );
}

export function CoverageView() {
  return (
    <Suspense
      fallback={
        <div className="mx-auto max-w-6xl space-y-4">
          <Skeleton className="h-8 w-64" />
          <Skeleton className="h-48 w-full" />
        </div>
      }
    >
      <CoverageBody />
    </Suspense>
  );
}

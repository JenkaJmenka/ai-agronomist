"use client";

import type { ReactNode } from "react";

import { SidePanel } from "@/components/ui/SidePanel";
import { Skeleton } from "@/components/ui/Skeleton";
import type { SiteChannel } from "@/features/coverage/api/coverage";
import { ChannelEditForm } from "@/features/coverage/components/ChannelEditForm";
import {
  type DescriptorSave,
  ProposalEditForm,
} from "@/features/coverage/components/ProposalEditForm";
import { useVocabulary } from "@/features/coverage/hooks/useCoverage";
import { displayKey } from "@/features/coverage/lib/vocabulary";

interface ChannelEditSheetProps {
  readonly channelKey: string;
  /** Undefined while the channel list is loading. */
  readonly channel: SiteChannel | undefined;
  readonly channelsLoading: boolean;
  readonly tenant: string;
  readonly gh: string;
  readonly onClose: () => void;
  /** Descriptor fields that replace the channel's stored ones in the form (e.g. an AI suggestion). */
  readonly prefill?: Partial<Pick<SiteChannel, "role" | "quantity" | "unit" | "location">>;
  /** When given, saving calls this instead of the declaration endpoint. */
  readonly onSave?: (input: DescriptorSave) => Promise<unknown>;
  /** Initial operator id for the overriding save's form. */
  readonly operatorId?: string;
  /** When given, shown instead of any form (e.g. the suggestion was already decided). */
  readonly notice?: string;
}

/** Sensor (channel) edit form in the shared right-hand side panel. */
export function ChannelEditSheet({
  channelKey,
  channel,
  channelsLoading,
  tenant,
  gh,
  onClose,
  prefill,
  onSave,
  operatorId,
  notice,
}: ChannelEditSheetProps) {
  const vocabulary = useVocabulary(gh);

  let body: ReactNode;
  if (vocabulary.isError) {
    body = (
      <p role="alert" className="text-sm text-sev-critical" data-testid="edit-sheet-error">
        Could not load the channel vocabulary: {vocabulary.error.message}
      </p>
    );
  } else if (channelsLoading || vocabulary.isPending) {
    body = (
      <div className="space-y-3" data-testid="edit-sheet-loading">
        <Skeleton className="h-9 w-full" />
        <Skeleton className="h-9 w-full" />
        <Skeleton className="h-9 w-full" />
      </div>
    );
  } else if (notice) {
    body = (
      <p role="status" className="text-sm text-text-muted" data-testid="edit-sheet-notice">
        {notice}
      </p>
    );
  } else if (!channel) {
    body = (
      <p className="text-sm text-text-muted" data-testid="edit-sheet-missing">
        This channel is not known for this greenhouse.
      </p>
    );
  } else if (onSave) {
    body = (
      <ProposalEditForm
        key={channel.channel_key}
        channel={{ ...channel, ...prefill }}
        vocabulary={vocabulary.data}
        onSave={onSave}
        initialOperatorId={operatorId}
      />
    );
  } else {
    body = (
      <ChannelEditForm
        key={channel.channel_key}
        channel={channel}
        vocabulary={vocabulary.data}
        tenant={tenant}
        gh={gh}
      />
    );
  }

  return (
    <SidePanel
      title={displayKey(channelKey)}
      titleId="channel-edit-title"
      testId="channel-edit-sheet"
      closeTestId="channel-edit-close"
      onClose={onClose}
    >
      <p className="text-sm text-text-muted">
        A role change takes effect for the per-site checks at their next run. It does not change
        today&apos;s upload rules.
      </p>
      {body}
    </SidePanel>
  );
}

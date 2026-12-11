"use client";

import { type ReactNode, useRef } from "react";

import { Skeleton } from "@/components/ui/Skeleton";
import type { SiteChannel } from "@/features/coverage/api/coverage";
import { ChannelEditForm } from "@/features/coverage/components/ChannelEditForm";
import {
  type DescriptorSave,
  ProposalEditForm,
} from "@/features/coverage/components/ProposalEditForm";
import { useVocabulary } from "@/features/coverage/hooks/useCoverage";
import { useFocusTrap } from "@/features/coverage/hooks/useFocusTrap";
import { useIsWide } from "@/features/coverage/hooks/useIsWide";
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

/**
 * Full-screen sheet below `md`, right-hand side panel from `md` up (the list
 * stays visible beside it). Focus is trapped; Esc and the close button close it.
 */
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
  const ref = useRef<HTMLDivElement>(null);
  useFocusTrap(ref, onClose);
  const vocabulary = useVocabulary(gh);
  // Modal only as the full-screen sheet; from md up the list beside it stays usable.
  const isWide = useIsWide();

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
    <div
      ref={ref}
      role="dialog"
      aria-modal={isWide ? undefined : true}
      aria-labelledby="channel-edit-title"
      tabIndex={-1}
      data-testid="channel-edit-sheet"
      className="fixed inset-0 z-50 flex flex-col overflow-hidden border-border bg-bg-elevated md:left-auto md:w-[20rem] lg:w-[28rem] md:border-l md:shadow-lg"
    >
      <div className="flex items-center justify-between gap-2 border-b border-border px-4 py-3">
        <h2 id="channel-edit-title" className="text-base font-semibold">
          {displayKey(channelKey)}
        </h2>
        <button
          type="button"
          data-testid="channel-edit-close"
          onClick={onClose}
          className="rounded-[var(--radius-control)] border border-border px-2 py-0.5 text-sm text-text-muted hover:border-accent hover:text-accent"
        >
          Close
        </button>
      </div>
      <div className="flex-1 space-y-4 overflow-y-auto px-4 py-3">
        <p className="text-sm text-text-muted">
          A role change takes effect for the per-site checks at their next run. It does not change
          today&apos;s upload rules.
        </p>
        {body}
      </div>
    </div>
  );
}

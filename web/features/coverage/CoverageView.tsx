"use client";

import { Suspense } from "react";

import { Skeleton } from "@/components/ui/Skeleton";
import { ChannelEditSheet } from "@/features/coverage/components/ChannelEditSheet";
import { ChannelsSection } from "@/features/coverage/components/ChannelsSection";
import { DetectorsSection } from "@/features/coverage/components/DetectorsSection";
import { useChannels, useDetectors } from "@/features/coverage/hooks/useCoverage";
import { useOpenChannel } from "@/features/coverage/hooks/useOpenChannel";
import { useScope } from "@/lib/useScope";

/** Reserves the side panel width (20rem at md, 28rem from lg) so the list stays usable beside it. */
function CoverageBody() {
  const { tenant, gh } = useScope();
  const channels = useChannels(tenant, gh);
  const detectors = useDetectors(tenant, gh);
  const [openKey, setOpenKey] = useOpenChannel();
  const openChannel = channels.data?.find((c) => c.channel_key === openKey);

  return (
    <div className={`mx-auto max-w-6xl space-y-6 ${openKey ? "md:pr-[20rem] lg:pr-[28rem]" : ""}`}>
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
        onOpen={setOpenKey}
      />

      <DetectorsSection
        detectors={detectors.data}
        isLoading={detectors.isPending}
        error={detectors.error}
      />

      {openKey ? (
        <ChannelEditSheet
          channelKey={openKey}
          channel={openChannel}
          channelsLoading={channels.isPending}
          tenant={tenant}
          gh={gh}
          onClose={() => setOpenKey(null)}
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

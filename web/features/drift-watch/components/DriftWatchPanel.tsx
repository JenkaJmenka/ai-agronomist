"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";

import { Button } from "@/components/ui/Button";
import { SidePanel } from "@/components/ui/SidePanel";
import { Skeleton } from "@/components/ui/Skeleton";
import type { DriftWatchEpisode, DriftWatchInput } from "@/features/drift-watch/api/driftWatch";
import { DriftChartThumbnail } from "@/features/drift-watch/components/DriftChartThumbnail";
import { DriftEpisodeDetails } from "@/features/drift-watch/components/DriftEpisodeDetails";
import { DriftFeedbackButtons } from "@/features/drift-watch/components/DriftFeedbackButtons";
import { DriftInputSummary } from "@/features/drift-watch/components/DriftInputSummary";
import type { DriftPanelMode } from "@/features/drift-watch/hooks/driftPanelTypes";
import type { DriftFocus } from "@/features/drift-watch/hooks/useDriftDeepLink";
import { useDriftPanel } from "@/features/drift-watch/hooks/useDriftPanel";
import { DASH, directionArrow, formatTs, offsetText } from "@/features/drift-watch/lib/driftFormat";
import { episodeKey } from "@/features/drift-watch/lib/driftSeries";
import { buildDriftChartHref } from "@/features/drift-watch/lib/driftWatchLink";
import { useScope } from "@/lib/useScope";

interface DriftWatchPanelProps {
  readonly mode: DriftPanelMode;
  readonly episode: DriftWatchEpisode | null;
  readonly input: DriftWatchInput | null;
  readonly inputId: string;
  readonly focus: DriftFocus | null;
}

const PANEL_IDS = {
  titleId: "drift-panel-title",
  testId: "drift-panel",
  closeTestId: "drift-panel-close",
} as const;

/** The Drift Watch detail panel (ADR-088 D2): one shared SidePanel, episode or input mode. */
export function DriftWatchPanel({ mode, episode, input, inputId, focus }: DriftWatchPanelProps) {
  const { close } = useDriftPanel();
  const { tenant, gh } = useScope();
  const search = useSearchParams();
  const carry = new URLSearchParams(search?.toString() ?? "");

  if (mode === "episode" && episode) {
    const arrow = directionArrow(episode.direction);
    const summary = [
      `First detected ${formatTs(episode.first_detected_ts)}`,
      `offset ${offsetText(episode) ?? DASH}`,
      ...(episode.ongoing ? ["ongoing"] : []),
    ].join(" · ");
    return (
      <SidePanel
        {...PANEL_IDS}
        title={`Episode · ${episode.target_channel} ${arrow}`}
        onClose={close}
      >
        <p className="text-sm text-text-muted" data-testid="drift-panel-summary">
          {summary}
        </p>
        <DriftChartThumbnail
          inputId={episode.input_id}
          channel={episode.target_channel}
          focus={{
            episodeKey:
              focus?.episodeKey ??
              episodeKey(episode.input_id, episode.direction, episode.first_detected_ts),
            episodeTs: focus?.episodeTs ?? episode.first_detected_ts,
          }}
        />
        <Button asChild variant="secondary" size="sm">
          <Link
            href={buildDriftChartHref(
              {
                tenant,
                gh,
                inputId: episode.input_id,
                episode: episode.first_detected_ts,
                direction: episode.direction,
              },
              carry,
            )}
            data-testid="drift-open-full"
          >
            Open full width
          </Link>
        </Button>
        <DriftEpisodeDetails episode={episode} />
        <DriftInputSummary input={input} />
        <DriftFeedbackButtons episode={episode} />
      </SidePanel>
    );
  }

  if (mode === "input") {
    return (
      <SidePanel
        {...PANEL_IDS}
        title={`Input · ${input?.target_channel ?? inputId}`}
        onClose={close}
      >
        <DriftChartThumbnail
          inputId={inputId}
          channel={input?.target_channel ?? inputId}
          focus={null}
        />
        <Button asChild variant="secondary" size="sm">
          <Link
            href={buildDriftChartHref({ tenant, gh, inputId }, carry)}
            data-testid="drift-open-full"
          >
            Open full width
          </Link>
        </Button>
        <DriftInputSummary input={input} />
      </SidePanel>
    );
  }

  return (
    <SidePanel {...PANEL_IDS} title="Episode" onClose={close}>
      <Skeleton className="h-48 w-full" />
    </SidePanel>
  );
}

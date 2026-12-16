"use client";

import type { MouseEvent } from "react";

import { Chip } from "@/components/ui/Chip";
import type { DriftWatchEpisode } from "@/features/drift-watch/api/driftWatch";
import { DriftFeedbackButtons } from "@/features/drift-watch/components/DriftFeedbackButtons";
import { DriftSparkline } from "@/features/drift-watch/components/DriftSparkline";
import { DASH, directionArrow, formatTs, offsetText } from "@/features/drift-watch/lib/driftFormat";
import { statusSeverity } from "@/features/drift-watch/lib/driftInputStatus";
import { directionWord, episodeKey } from "@/features/drift-watch/lib/driftSeries";

interface DriftReviewRowProps {
  readonly episode: DriftWatchEpisode;
  /** The input's current status (or its status at detection when the input is gone). */
  readonly inputStatus: string;
  /** The deep-linked / open episode: persistently highlighted. */
  readonly linked: boolean;
  readonly onOpen: (episode: DriftWatchEpisode) => void;
}

const TD_CLASS = "py-2 pr-4 text-sm";
/** Clicks on these never open the panel (a review button must not open it). */
const INTERACTIVE = "button, a, input, select";

/** One row of the "Episodes to review" table (ADR-088 D6). */
export function DriftReviewRow({ episode, inputStatus, linked, onOpen }: DriftReviewRowProps) {
  const offsetStr = offsetText(episode);
  const dWord = directionWord(episode.direction);
  const arrow = directionArrow(episode.direction);

  const onRowClick = (event: MouseEvent<HTMLTableRowElement>) => {
    const target = event.target;
    if (target instanceof Element && target.closest(INTERACTIVE)) return;
    onOpen(episode);
  };

  return (
    <tr
      data-testid="drift-episode-row"
      data-armed={String(episode.armed)}
      data-linked={linked ? "true" : undefined}
      data-episode-key={episodeKey(episode.input_id, episode.direction, episode.first_detected_ts)}
      onClick={onRowClick}
      className={`cursor-pointer border-b border-border last:border-0 hover:bg-accent-soft data-[highlighted=true]:bg-accent-soft data-[linked=true]:bg-accent-soft data-[linked=true]:shadow-[inset_3px_0_0_var(--accent)] ${episode.armed ? "" : "opacity-60"}`}
    >
      <td className={`${TD_CLASS} tabular-nums text-text-muted`}>
        {formatTs(episode.first_detected_ts)}
      </td>
      <td className={TD_CLASS}>
        <button
          type="button"
          data-testid="episode-open"
          className="font-medium text-text hover:text-accent hover:underline"
          onClick={() => onOpen(episode)}
        >
          {episode.target_channel}
        </button>
      </td>
      <td className={`${TD_CLASS} tabular-nums text-text`}>
        <span role="img" aria-label={dWord} title={dWord} data-testid="episode-direction-arrow">
          {arrow}
        </span>
      </td>
      <td className={`${TD_CLASS} tabular-nums text-text`}>
        {offsetStr ?? <span className="text-text-muted">{DASH}</span>}
      </td>
      <td className={TD_CLASS}>
        <DriftSparkline
          inputId={episode.input_id}
          channel={episode.target_channel}
          spanFrom={episode.onset_estimate_ts ?? episode.first_detected_ts}
          spanTo={episode.last_confirmed_ts}
        />
      </td>
      <td className={TD_CLASS}>
        <span data-testid="episode-input-status">
          <Chip severity={statusSeverity(inputStatus)}>{inputStatus}</Chip>
        </span>
        {episode.suppressed_by ? (
          <div className="mt-1 text-xs text-text-muted" data-testid="episode-suppressed">
            suppressed (stuck sensor)
          </div>
        ) : null}
      </td>
      <td className="py-2">
        <DriftFeedbackButtons episode={episode} />
      </td>
    </tr>
  );
}

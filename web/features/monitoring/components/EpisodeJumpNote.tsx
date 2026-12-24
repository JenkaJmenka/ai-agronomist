"use client";

import { Button } from "@/components/ui/Button";

interface EpisodeJumpNoteProps {
  readonly from: string;
  readonly to: string;
  readonly onClear: () => void;
}

/** Same `YYYY-MM-DDTHH:MM` (UTC) form as the page's window label. */
function formatLikeWindowLabel(value: string): string {
  const date = new Date(value);
  return Number.isFinite(date.getTime()) ? date.toISOString().slice(0, 16) : value;
}

/** Names the episode span a jump carried; Clear drops the episode keys. */
export function EpisodeJumpNote({ from, to, onClear }: EpisodeJumpNoteProps) {
  return (
    <div
      className="mb-3 flex flex-wrap items-center justify-between gap-2 text-sm text-text-muted"
      data-testid="episode-jump-note"
    >
      <p className="tabular-nums">
        Episode from the alert: {formatLikeWindowLabel(from)} to {formatLikeWindowLabel(to)}
      </p>
      <Button
        type="button"
        variant="secondary"
        size="sm"
        onClick={onClear}
        data-testid="episode-jump-clear"
      >
        Clear
      </Button>
    </div>
  );
}

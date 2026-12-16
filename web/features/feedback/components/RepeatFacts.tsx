"use client";

import type { ReactNode } from "react";

import { Skeleton } from "@/components/ui/Skeleton";
import type { EpisodeRepeats, NoLevelReason } from "@/features/feedback/api/ai-review";
import { useEpisodeRepeats } from "@/features/feedback/hooks/useEpisodeRepeats";

/** One plain sentence per reason the level could not be compared (ADR-085 §3.4). */
export const NO_LEVEL_SENTENCES: Record<NoLevelReason, string> = {
  detector_gives_no_level: "This detector gives no level.",
  level_missing: "This episode has no recorded level, so levels cannot be compared.",
  width_missing: "The level width is not known, so levels cannot be compared.",
  too_many_episodes: "There are too many episodes to compare levels.",
};

/** The calendar date of an ISO timestamp (UTC, as the server sends it). */
function day(ts: string | null | undefined): string {
  return (ts ?? "").slice(0, 10);
}

function times(n: number): string {
  return n === 1 ? "1 other time" : `${n} other times`;
}

/** The repeat facts in words: how many and when, never where (ADR-085 §3.1). */
function RepeatFactsText({ facts }: { readonly facts: EpisodeRepeats }) {
  const same = facts.same_detector;
  const level = facts.same_level;
  const first = day(same.first_onset);
  const last = day(same.last_onset);
  const others = facts.others_without_level;
  return (
    <div className="space-y-1 text-sm" data-testid="repeat-facts-text">
      <p data-testid="repeat-facts-count">
        This detector fired {times(same.count)} on this sensor between {day(facts.window_start)} and{" "}
        {day(facts.window_end)} ({same.earlier_count} before this one).
      </p>
      {level ? (
        <p data-testid="repeat-facts-same-level">{level.count} of them at the same level.</p>
      ) : null}
      {!level && facts.no_level_reason ? (
        <p data-testid="repeat-facts-no-level" className="text-text-muted">
          {NO_LEVEL_SENTENCES[facts.no_level_reason]}
        </p>
      ) : null}
      {level && typeof others === "number" && others > 0 ? (
        <p data-testid="repeat-facts-without-level" className="text-text-muted">
          {others} of them have no level.
        </p>
      ) : null}
      {first || last ? (
        <p data-testid="repeat-facts-dates" className="text-text-muted">
          {first ? `The first was on ${first}.` : ""}
          {first && last ? " " : ""}
          {last ? `The last was on ${last}.` : ""}
        </p>
      ) : null}
      {facts.includes_shadow ? (
        <p data-testid="repeat-facts-shadow" className="text-text-muted">
          Shadow episodes included.
        </p>
      ) : null}
    </div>
  );
}

/** Repeat facts of one episode, with its own loading, error and empty states. */
export function RepeatFacts({ recordId }: { readonly recordId: string }) {
  const query = useEpisodeRepeats(recordId);

  let body: ReactNode;
  if (query.isLoading) {
    body = (
      <div data-testid="repeat-facts-loading">
        <Skeleton className="h-12 w-full" />
      </div>
    );
  } else if (query.isError) {
    body = (
      <p role="alert" data-testid="repeat-facts-error" className="text-sm text-sev-critical">
        Could not load the repeat facts.
      </p>
    );
  } else if (!query.data) {
    body = (
      <p data-testid="repeat-facts-empty" className="text-sm text-text-muted">
        No repeat facts for this episode.
      </p>
    );
  } else {
    body = <RepeatFactsText facts={query.data} />;
  }

  return (
    <section data-testid="repeat-facts" className="space-y-1.5">
      <h3 className="text-sm font-semibold">Repeats</h3>
      {body}
    </section>
  );
}

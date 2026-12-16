/** Types of the Drift Watch detail panel, shared by the panel hook and component (ADR-089 D5). */

import type { DriftWatchEpisode, DriftWatchInput } from "@/features/drift-watch/api/driftWatch";
import type { DriftFocus } from "@/features/drift-watch/hooks/useDriftDeepLink";

export type DriftPanelMode = "episode" | "input" | "loading";

export interface DriftPanelTarget {
  readonly mode: DriftPanelMode;
  readonly episode: DriftWatchEpisode | null;
  readonly input: DriftWatchInput | null;
  readonly inputId: string;
  readonly focus: DriftFocus | null;
}

"use client";

import { parseAsInteger, useQueryState } from "nuqs";

/** URL key of the proposal being edited in the sheet ("Edit and confirm" / "Set manually"). */
export const OPEN_PROPOSAL_KEY = "edit_proposal";

/** The proposal under edit lives in the URL beside `edit_channel`, so a reload reopens it. */
export function useOpenProposal(): readonly [number | null, (id: number | null) => void] {
  const [id, setId] = useQueryState(OPEN_PROPOSAL_KEY, parseAsInteger);
  return [id, (next) => void setId(next)] as const;
}

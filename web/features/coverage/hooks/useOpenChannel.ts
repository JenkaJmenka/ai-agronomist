"use client";

import { parseAsString, useQueryState } from "nuqs";

/**
 * URL key of the open edit sheet. Not `channel`: that is a shared dashboard key
 * (`DASHBOARD_QUERY_KEYS`, anomaly-jump focus) the sidebar carries to every
 * page, so it would open the sheet on arrival and leak the key back out.
 */
export const OPEN_CHANNEL_KEY = "edit_channel";

/** The channel whose edit sheet is open lives in the URL, so a reload reopens it. */
export function useOpenChannel(): readonly [string | null, (key: string | null) => void] {
  const [channel, setChannel] = useQueryState(OPEN_CHANNEL_KEY, parseAsString);
  return [channel, (key) => void setChannel(key)] as const;
}

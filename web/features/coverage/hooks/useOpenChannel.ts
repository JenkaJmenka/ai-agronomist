"use client";

import { parseAsString, useQueryState } from "nuqs";

/** The channel whose edit sheet is open lives in the URL (`?channel=`), so a reload reopens it. */
export function useOpenChannel(): readonly [string | null, (key: string | null) => void] {
  const [channel, setChannel] = useQueryState("channel", parseAsString);
  return [channel, (key) => void setChannel(key)] as const;
}

"use client";

import { useSyncExternalStore } from "react";

/** Tailwind's `md` breakpoint: from here up the edit sheet is a side panel. */
const WIDE_QUERY = "(min-width: 48rem)";

function subscribe(onChange: () => void): () => void {
  const media = window.matchMedia(WIDE_QUERY);
  media.addEventListener("change", onChange);
  return () => media.removeEventListener("change", onChange);
}

/** True from `md` up; false on the server and below `md`. */
export function useIsWide(): boolean {
  return useSyncExternalStore(
    subscribe,
    () => window.matchMedia(WIDE_QUERY).matches,
    () => false,
  );
}

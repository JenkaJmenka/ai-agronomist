"use client";

import { parseAsString, useQueryState } from "nuqs";

/** The open explanation's record id lives in the URL (`explanation`), so a reload reopens it. */
export function useOpenExplanation() {
  return useQueryState("explanation", parseAsString);
}

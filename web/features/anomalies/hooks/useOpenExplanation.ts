"use client";

import { parseAsString, useQueryState } from "nuqs";

/**
 * The open explanation's record id lives in the URL (`explanation`), so a reload reopens it.
 * `.`, `..` and empty are not valid ids (they would change the request path): read as closed.
 */
export function useOpenExplanation() {
  const [id, setId] = useQueryState("explanation", parseAsString);
  const safe = id === "." || id === ".." || id === "" ? null : id;
  return [safe, setId] as const;
}

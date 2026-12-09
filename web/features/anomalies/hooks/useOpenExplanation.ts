"use client";

import { parseAsString, useQueryState } from "nuqs";

const UNSAFE_ID = /[/\\]/;

/**
 * The open explanation's record id lives in the URL (`explanation`), so a reload reopens it.
 * `.`, `..`, empty and ids containing a slash or backslash are not valid ids (they would
 * change the request path): read as closed.
 */
export function useOpenExplanation() {
  const [id, setId] = useQueryState("explanation", parseAsString);
  const invalid = id === "." || id === ".." || id === "" || (id !== null && UNSAFE_ID.test(id));
  const safe = invalid ? null : id;
  return [safe, setId] as const;
}

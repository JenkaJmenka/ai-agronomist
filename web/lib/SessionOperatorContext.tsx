"use client";

import { createContext, type ReactNode, useContext } from "react";

/** Sent when there is no session email (tests, a render during sign-out). */
export const FALLBACK_OPERATOR_ID = "operator";

/** The API caps `operator_id` at 255 characters. */
const OPERATOR_ID_MAX = 255;

/**
 * The signed-in user's email, threaded down from `app/layout.tsx` through
 * `app/providers.tsx` like `SessionTenantContext`. Committing actions on the
 * Sensors & coverage page record it as `operator_id` instead of asking the
 * operator to type an id.
 */
const SessionOperatorContext = createContext<string | null>(null);

export function SessionOperatorProvider({
  email,
  children,
}: {
  readonly email: string | null;
  readonly children: ReactNode;
}) {
  return <SessionOperatorContext value={email}>{children}</SessionOperatorContext>;
}

/** The session email, or `"operator"` when there is none; never empty. */
export function useOperatorId(): string {
  const email = useContext(SessionOperatorContext)?.trim();
  return email ? email.slice(0, OPERATOR_ID_MAX) : FALLBACK_OPERATOR_ID;
}

"use client";

import { createContext, type ReactNode, useContext } from "react";

import { operatorIdFromEmail } from "@/lib/operatorId";

/**
 * The signed-in user's email, threaded down from `app/layout.tsx` through
 * `app/providers.tsx` like `SessionTenantContext`. Committing actions
 * (Sensors & coverage, feedback verdicts) send it as `operator_id`, so the
 * request body carries the signed-in user's email address. The BFF replaces
 * that value with the one from the session before it reaches the API
 * (`lib/auth/operatorBodyRewrite.ts`); the browser value is never trusted.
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

/** The session email (at most 255 code points), or `"operator"` when there is none. */
export function useOperatorId(): string {
  return operatorIdFromEmail(useContext(SessionOperatorContext));
}

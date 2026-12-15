import type { NextRequest } from "next/server";
import { NextResponse } from "next/server";

import { auth } from "@/auth";
import { isKbReviewer } from "@/lib/auth/db";
import { overwriteTenantIdInJsonBody } from "@/lib/auth/tenantBodyRewrite";

import { forwardToUpstream, type UpstreamForwardRequest } from "./forwardToUpstream";
import { kbReviewApiPath } from "./kbReviewPath";

/**
 * Guarded BFF handler for the knowledge-base review API (ADR-066 section 15.5).
 *
 * The generic catch-all route forwards any path with the one shared
 * `API_KEY`, and the web app has no roles. Review calls therefore get their
 * own route, their own credential (`KB_REVIEW_API_KEY`, a key with the
 * `kb_review` scope) and a per-call check of the person against
 * `auth.kb_reviewers`. The role is never put into the session token, so a
 * removed row stops working at once.
 *
 * Upstream headers are built from nothing: only content-type and accept are
 * copied from the request, and `X-Reviewer-Id` is always the session's
 * email — a browser can never choose its own reviewer id, API key or tenant.
 * The review key never falls back to the general `API_KEY`.
 *
 * A path is forwarded only when every segment matches the allow-list
 * `^[A-Za-z0-9_-]{1,128}$` (`kbReviewApiPath`, ADR-070 D1); anything else is 404.
 */

interface KbReviewSession {
  readonly user?: { readonly tenantId?: string; readonly email?: string | null };
}

export interface KbReviewHandlerDeps {
  readonly getSession: () => Promise<KbReviewSession | null>;
  readonly isReviewer: (email: string) => Promise<boolean>;
  readonly reviewApiKey: () => string | undefined;
  readonly forward: (request: UpstreamForwardRequest) => Promise<NextResponse>;
}

const ALLOWED_METHODS = new Set(["GET", "POST"]);
const PASSTHROUGH_HEADERS = ["content-type", "accept"] as const;

const defaultDeps: KbReviewHandlerDeps = {
  getSession: () => auth(),
  isReviewer: isKbReviewer,
  reviewApiKey: () => process.env.KB_REVIEW_API_KEY,
  forward: forwardToUpstream,
};

const LOG_CODE_PATTERN = /^[A-Za-z0-9_]{1,64}$/;

/**
 * The only facts a failed lookup may log (ADR-070 D3): the error's name and a
 * short code such as SQLSTATE `42P01`. Never the message, the stack or the
 * object itself: a driver error can carry the connection URL with its password.
 */
function describeLookupError(err: unknown): { name: string; code: string | undefined } {
  const name = err instanceof Error ? err.name : typeof err;
  const rawCode =
    typeof err === "object" && err !== null ? (err as { code?: unknown }).code : undefined;
  const code = typeof rawCode === "string" && LOG_CODE_PATTERN.test(rawCode) ? rawCode : undefined;
  return { name, code };
}

export function createKbReviewHandler(deps: Partial<KbReviewHandlerDeps> = {}) {
  const { getSession, isReviewer, reviewApiKey, forward } = { ...defaultDeps, ...deps };

  return async function handleKbReview(req: NextRequest, path: string[]): Promise<NextResponse> {
    if (!ALLOWED_METHODS.has(req.method)) {
      return NextResponse.json(
        { detail: "Method not allowed" },
        { status: 405, headers: { allow: "GET, POST" } },
      );
    }

    const session = await getSession();
    const tenantId = session?.user?.tenantId;
    const rawEmail = session?.user?.email;
    if (!tenantId || !rawEmail) {
      return NextResponse.json({ detail: "Unauthorized" }, { status: 401 });
    }
    const reviewerId = rawEmail.trim().toLowerCase();
    if (!reviewerId) {
      return NextResponse.json({ detail: "Unauthorized" }, { status: 401 });
    }

    const apiKey = reviewApiKey();
    if (!apiKey) {
      return NextResponse.json(
        { detail: "Knowledge-base review is not configured" },
        { status: 503 },
      );
    }

    let allowed: boolean;
    try {
      allowed = await isReviewer(reviewerId);
    } catch (err) {
      console.error("kbReview: reviewer lookup failed", describeLookupError(err));
      return NextResponse.json({ detail: "Reviewer lookup unavailable" }, { status: 503 });
    }
    if (!allowed) {
      return NextResponse.json({ detail: "Reviewer role required" }, { status: 403 });
    }

    const apiPath = kbReviewApiPath(path);
    if (apiPath === null) {
      return NextResponse.json({ detail: "Not found" }, { status: 404 });
    }

    const searchParams = new URLSearchParams(req.nextUrl.search);
    searchParams.set("tenant_id", tenantId);

    const headers = new Headers();
    for (const name of PASSTHROUGH_HEADERS) {
      const value = req.headers.get(name);
      if (value) headers.set(name, value);
    }
    headers.set("X-Reviewer-Id", reviewerId);

    let body: string | undefined;
    if (req.method === "POST") {
      const raw = await req.text();
      const isJson = (req.headers.get("content-type") ?? "")
        .toLowerCase()
        .startsWith("application/json");
      body = isJson ? overwriteTenantIdInJsonBody(raw, tenantId) : raw;
    }

    return forward({
      method: req.method,
      apiPath,
      search: `?${searchParams.toString()}`,
      tenantId,
      headers,
      body,
      apiKey,
      profilePhase: "bff.kbReview",
    });
  };
}

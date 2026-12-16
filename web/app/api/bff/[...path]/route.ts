import { type NextRequest, NextResponse } from "next/server";

import {
  decodeOperatorHeader,
  isOperatorStampedPath,
  OPERATOR_HEADER,
  overwriteOperatorIdInJsonBody,
} from "@/lib/auth/operatorBodyRewrite";
import { overwriteTenantIdInJsonBody } from "@/lib/auth/tenantBodyRewrite";
import { operatorIdFromEmail } from "@/lib/operatorId";

import { forwardToUpstream } from "../_lib/forwardToUpstream";
import { isKbReviewUpstreamPath } from "../_lib/kbReviewPath";

/**
 * BFF proxy (plan §3, §5-G8): the browser only ever talks to this handler.
 * The FastAPI base URL and API key stay server-side (see `_lib/forwardToUpstream.ts`).
 *
 * The CSV upload routes are NOT handled here — see the dedicated routes
 * under `../inference/upload` and `../inference/upload-async` (and their
 * shared comment in `_lib/uploadRouteHandler.ts`) for why.
 */
const PASSTHROUGH_HEADERS = ["content-type", "accept"] as const;

async function proxy(req: NextRequest, path: string[]): Promise<NextResponse> {
  // proxy.ts stamps this from the session before any request reaches here;
  // a request that arrives without it slipped past auth somehow — 401
  // rather than ever forwarding it upstream unscoped.
  const tenantId = req.headers.get("x-tenant-id");
  if (!tenantId) {
    return NextResponse.json({ detail: "Unauthorized" }, { status: 401 });
  }

  // Review calls go only through the dedicated kb/review route, which checks
  // the person against auth.kb_reviewers (ADR-066 section 15.5, ADR-070 D5);
  // a path here that resolves to the review API is refused, nothing forwarded.
  if (isKbReviewUpstreamPath(path.join("/"))) {
    return NextResponse.json({ detail: "Not found" }, { status: 404 });
  }

  // The client has no business choosing a tenant — overwrite the session's
  // tenant in, never trust what it sent, and never reject a mismatch (the
  // API does that; the FE's own `useScope()` still defaults to a fixed
  // tenant, so a mismatch here is routine, not an attack). Only touch the
  // param on routes that already carry one — adding it to a route that
  // never expected it risks an "unknown query param" rejection upstream
  // that this route never used to produce.
  const searchParams = new URLSearchParams(req.nextUrl.search);
  if (searchParams.has("tenant_id")) {
    searchParams.set("tenant_id", tenantId);
  }
  const search = searchParams.size > 0 ? `?${searchParams.toString()}` : "";

  const headers = new Headers();
  for (const name of PASSTHROUGH_HEADERS) {
    const value = req.headers.get(name);
    if (value) headers.set(name, value);
  }

  const hasBody = req.method !== "GET" && req.method !== "HEAD";
  const isJsonBody =
    hasBody && (req.headers.get("content-type") ?? "").toLowerCase().startsWith("application/json");
  // Routes that record who acted are always buffered, whatever content type
  // the client claims: FastAPI parses a body without a content-type header
  // as JSON, so that must not slip past the operator rewrite below.
  const stampsOperator = hasBody && isOperatorStampedPath(path.join("/"));

  let body: BodyInit | undefined;
  let duplex = false;
  if (isJsonBody || stampsOperator) {
    // JSON bodies are small enough to buffer, and buffering is the only way
    // to rewrite a `tenant_id` field the client may have sent — the same
    // overwrite-don't-reject rule as the query param above. Every other
    // content type (multipart uploads, binary, none) on any other route is
    // left as a streamed pass-through exactly as before.
    const tenantScoped = overwriteTenantIdInJsonBody(await req.text(), tenantId);
    // Who acted comes from the session too (review PR-328 M1): proxy.ts
    // stamps the operator header; the client's `operator_id` never wins.
    // A missing header falls back to "operator", never to the client value.
    body = stampsOperator
      ? overwriteOperatorIdInJsonBody(
          tenantScoped,
          operatorIdFromEmail(decodeOperatorHeader(req.headers.get(OPERATOR_HEADER))),
        )
      : tenantScoped;
  } else if (hasBody) {
    body = req.body ?? undefined;
    // Streamed request bodies require duplex on Node fetch.
    duplex = Boolean(req.body);
  }

  return forwardToUpstream({
    method: req.method,
    apiPath: path.join("/"),
    search,
    tenantId,
    headers,
    body,
    duplex,
    profilePhase: "bff.proxy",
  });
}

interface RouteContext {
  params: Promise<{ path: string[] }>;
}

export async function GET(req: NextRequest, ctx: RouteContext) {
  return proxy(req, (await ctx.params).path);
}

export async function POST(req: NextRequest, ctx: RouteContext) {
  return proxy(req, (await ctx.params).path);
}

export async function PUT(req: NextRequest, ctx: RouteContext) {
  return proxy(req, (await ctx.params).path);
}

export async function DELETE(req: NextRequest, ctx: RouteContext) {
  return proxy(req, (await ctx.params).path);
}

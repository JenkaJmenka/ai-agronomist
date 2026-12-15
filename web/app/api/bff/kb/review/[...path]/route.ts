import type { NextRequest } from "next/server";

import { createKbReviewHandler } from "../../../_lib/kbReviewRouteHandler";

/**
 * Knowledge-base review BFF route (ADR-066 section 15.5). More specific than
 * the generic `[...path]` proxy, so review calls never take the shared
 * `API_KEY` path. GET and POST only — see `_lib/kbReviewRouteHandler.ts`.
 */
const handle = createKbReviewHandler();

interface RouteContext {
  params: Promise<{ path: string[] }>;
}

export async function GET(req: NextRequest, ctx: RouteContext) {
  return handle(req, (await ctx.params).path);
}

export async function POST(req: NextRequest, ctx: RouteContext) {
  return handle(req, (await ctx.params).path);
}

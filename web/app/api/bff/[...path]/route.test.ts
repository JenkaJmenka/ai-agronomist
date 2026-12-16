import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { GET, POST, PUT } from "./route";

/**
 * Regression coverage for the production 403 bug (security phase 2
 * follow-up): a signed-in session's tenant must reach the API even when the
 * FE's `useScope()`-driven query params or a stale JSON body field disagree
 * with it — the BFF overwrites, the API no longer needs to reject a
 * mismatch it never sees. Assertions are on what is forwarded upstream
 * (the mocked `fetch` call), not on the response.
 */

function stubUpstreamFetch(): ReturnType<typeof vi.fn> {
  const fetchMock = vi.fn().mockResolvedValue(new Response("{}", { status: 200 }));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("BFF catch-all proxy — tenant overwrite", () => {
  it("overwrites a mismatched tenant_id query param with the session tenant", async () => {
    const fetchMock = stubUpstreamFetch();
    const req = new NextRequest(
      "http://localhost/api/bff/readings/window?tenant_id=tenant_1&gh=gh_A",
      { headers: { "x-tenant-id": "tenant_2" } },
    );

    await GET(req, { params: Promise.resolve({ path: ["readings", "window"] }) });

    expect(fetchMock).toHaveBeenCalledOnce();
    const [target, init] = fetchMock.mock.calls[0] as [URL, RequestInit];
    expect(new URL(target.toString()).searchParams.get("tenant_id")).toBe("tenant_2");
    // Unrelated params pass through untouched.
    expect(new URL(target.toString()).searchParams.get("gh")).toBe("gh_A");
    expect((init.headers as Headers).get("X-Tenant-Id")).toBe("tenant_2");
  });

  it("does not add tenant_id to a route whose query string never had it", async () => {
    const fetchMock = stubUpstreamFetch();
    const req = new NextRequest("http://localhost/api/bff/monitoring/metrics", {
      headers: { "x-tenant-id": "tenant_2" },
    });

    await GET(req, { params: Promise.resolve({ path: ["monitoring", "metrics"] }) });

    const [target] = fetchMock.mock.calls[0] as [URL, RequestInit];
    expect(new URL(target.toString()).searchParams.has("tenant_id")).toBe(false);
  });

  it("overwrites a mismatched tenant_id field in a JSON request body", async () => {
    const fetchMock = stubUpstreamFetch();
    const req = new NextRequest("http://localhost/api/bff/incidents/store", {
      method: "POST",
      headers: { "x-tenant-id": "tenant_2", "content-type": "application/json" },
      body: JSON.stringify({ tenant_id: "tenant_1", incident_type: "high_temp" }),
    });

    await POST(req, { params: Promise.resolve({ path: ["incidents", "store"] }) });

    expect(fetchMock).toHaveBeenCalledOnce();
    const [, init] = fetchMock.mock.calls[0] as [URL, RequestInit];
    expect(JSON.parse(init.body as string)).toEqual({
      tenant_id: "tenant_2",
      incident_type: "high_temp",
    });
  });

  it("never adds tenant_id to a JSON body that didn't already carry it", async () => {
    const fetchMock = stubUpstreamFetch();
    const req = new NextRequest("http://localhost/api/bff/some/route", {
      method: "POST",
      headers: { "x-tenant-id": "tenant_2", "content-type": "application/json" },
      body: JSON.stringify({ foo: "bar" }),
    });

    await POST(req, { params: Promise.resolve({ path: ["some", "route"] }) });

    const [, init] = fetchMock.mock.calls[0] as [URL, RequestInit];
    expect(JSON.parse(init.body as string)).toEqual({ foo: "bar" });
  });

  it("leaves a non-JSON body (e.g. multipart upload) streamed through untouched", async () => {
    const fetchMock = stubUpstreamFetch();
    const formData = new FormData();
    formData.set("file", new Blob(["a,b,c"], { type: "text/csv" }), "data.csv");
    const req = new NextRequest("http://localhost/api/bff/upload", {
      method: "POST",
      headers: { "x-tenant-id": "tenant_2" },
      body: formData,
    });

    await POST(req, { params: Promise.resolve({ path: ["upload"] }) });

    expect(fetchMock).toHaveBeenCalledOnce();
    const [, init] = fetchMock.mock.calls[0] as [URL, RequestInit];
    // Body is passed through as the original stream/object, not re-encoded
    // as a JSON string — this route must never have parsed it as JSON.
    expect(typeof init.body).not.toBe("string");
  });

  it("401s before ever calling fetch when the session tenant header is missing", async () => {
    const fetchMock = stubUpstreamFetch();
    const req = new NextRequest("http://localhost/api/bff/readings/window?tenant_id=tenant_1");

    const res = await GET(req, { params: Promise.resolve({ path: ["readings", "window"] }) });

    expect(res.status).toBe(401);
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe("BFF catch-all proxy: review paths are fenced off", () => {
  const REVIEW_PATHS = [
    ["kb", "review", "chunks"],
    ["kb", "review"],
    ["kb/review/chunks"],
    ["kb%2Freview", "chunks"],
    ["x", "..", "kb", "review", "chunks"],
    ["KB", "Review", "chunks"],
  ];
  const CASES: [string, string[]][] = [
    ...REVIEW_PATHS.map((path): [string, string[]] => ["GET", path]),
    ["POST", ["kb", "review", "chunks"]],
  ];

  it.each(
    CASES,
  )("refuses kb/review paths with 404 and never calls fetch: %s %j", async (method, path) => {
    const fetchMock = stubUpstreamFetch();
    const req =
      method === "POST"
        ? new NextRequest("http://localhost/api/bff/x", {
            method: "POST",
            headers: { "x-tenant-id": "tenant_2", "content-type": "application/json" },
            body: JSON.stringify({ decision: "approve" }),
          })
        : new NextRequest("http://localhost/api/bff/x", { headers: { "x-tenant-id": "tenant_2" } });
    const handler = method === "POST" ? POST : GET;

    const res = await handler(req, { params: Promise.resolve({ path }) });

    expect(res.status).toBe(404);
    expect(await res.json()).toEqual({ detail: "Not found" });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each([
    [["kb", "reviewers"], "/api/kb/reviewers"],
    [["kb", "search"], "/api/kb/search"],
  ])("still forwards kb paths that are not review paths: %j", async (path, pathname) => {
    const fetchMock = stubUpstreamFetch();
    const req = new NextRequest("http://localhost/api/bff/x", {
      headers: { "x-tenant-id": "tenant_2" },
    });

    await GET(req, { params: Promise.resolve({ path }) });

    expect(fetchMock).toHaveBeenCalledOnce();
    const [target] = fetchMock.mock.calls[0] as [URL, RequestInit];
    expect(new URL(target.toString()).pathname).toBe(pathname);
  });
});

describe("BFF catch-all proxy: operator_id comes from the session (review PR-328 M1)", () => {
  const SESSION_OPERATOR = "anna@example.com";

  function jsonRequest(
    method: "POST" | "PUT",
    body: unknown,
    headers: Record<string, string> = {},
  ): NextRequest {
    return new NextRequest("http://localhost/api/bff/x", {
      method,
      headers: {
        "x-tenant-id": "tenant_2",
        "x-operator-id": encodeURIComponent(SESSION_OPERATOR),
        "content-type": "application/json",
        ...headers,
      },
      body: JSON.stringify(body),
    });
  }

  function forwardedBody(fetchMock: ReturnType<typeof vi.fn>): unknown {
    const [, init] = fetchMock.mock.calls[0] as [URL, RequestInit];
    return JSON.parse(init.body as string);
  }

  it.each([
    ["PUT", ["greenhouses", "gh A", "detectors", "range", "mute"]],
    ["PUT", ["greenhouses", "gh_1", "channels", "declaration"]],
    ["POST", ["greenhouses", "gh_1", "channel-mapping", "runs"]],
    ["PUT", ["greenhouses", "gh_1", "channel-mapping", "proposals", "p-1"]],
    ["POST", ["feedback", "mark-anomaly"]],
    ["POST", ["feedback", "episode-verdict"]],
  ] as const)("%s %j: the session operator overwrites a spoofed operator_id", async (method, path) => {
    const fetchMock = stubUpstreamFetch();
    const handler = method === "POST" ? POST : PUT;
    const req = jsonRequest(method, {
      tenant_id: "tenant_1",
      operator_id: "someone-else@example.com",
      muted: true,
    });

    await handler(req, { params: Promise.resolve({ path: [...path] }) });

    expect(fetchMock).toHaveBeenCalledOnce();
    expect(forwardedBody(fetchMock)).toEqual({
      tenant_id: "tenant_2",
      operator_id: SESSION_OPERATOR,
      muted: true,
    });
  });

  it("adds operator_id on a stamped route when the client left it out", async () => {
    const fetchMock = stubUpstreamFetch();
    const req = jsonRequest("PUT", { tenant_id: "tenant_1", muted: false });

    await PUT(req, {
      params: Promise.resolve({ path: ["greenhouses", "gh_1", "detectors", "range", "mute"] }),
    });

    expect(forwardedBody(fetchMock)).toEqual({
      tenant_id: "tenant_2",
      muted: false,
      operator_id: SESSION_OPERATOR,
    });
  });

  it("falls back to 'operator', never to the client value, when the session header is missing", async () => {
    const fetchMock = stubUpstreamFetch();
    const req = new NextRequest("http://localhost/api/bff/x", {
      method: "PUT",
      headers: { "x-tenant-id": "tenant_2", "content-type": "application/json" },
      body: JSON.stringify({ tenant_id: "tenant_1", operator_id: "spoof@example.com" }),
    });

    await PUT(req, {
      params: Promise.resolve({ path: ["greenhouses", "gh_1", "channels", "declaration"] }),
    });

    expect(forwardedBody(fetchMock)).toMatchObject({ operator_id: "operator" });
  });

  it("decodes a URI-encoded non-ASCII session email and caps it at 255 code points", async () => {
    const fetchMock = stubUpstreamFetch();
    const longEmail = `${"a".repeat(254)}\u{1F600}rest@example.com`;
    const req = jsonRequest(
      "PUT",
      { tenant_id: "tenant_1", operator_id: "x" },
      { "x-operator-id": encodeURIComponent(longEmail) },
    );

    await PUT(req, {
      params: Promise.resolve({ path: ["greenhouses", "gh_1", "detectors", "range", "mute"] }),
    });

    const { operator_id } = forwardedBody(fetchMock) as { operator_id: string };
    expect(Array.from(operator_id)).toHaveLength(255);
    expect(operator_id.endsWith("\u{1F600}")).toBe(true);
  });

  it("rewrites a stamped route even when the client sends no JSON content type", async () => {
    const fetchMock = stubUpstreamFetch();
    const req = new NextRequest("http://localhost/api/bff/x", {
      method: "PUT",
      headers: { "x-tenant-id": "tenant_2", "x-operator-id": SESSION_OPERATOR },
      body: JSON.stringify({ tenant_id: "tenant_1", operator_id: "spoof@example.com" }),
    });

    await PUT(req, {
      params: Promise.resolve({ path: ["greenhouses", "gh_1", "detectors", "range", "mute"] }),
    });

    expect(forwardedBody(fetchMock)).toMatchObject({ operator_id: SESSION_OPERATOR });
  });

  it("leaves operator_id alone on routes where it names someone else (record-outcome)", async () => {
    const fetchMock = stubUpstreamFetch();
    const req = jsonRequest("POST", { operator_id: "operator_7", customer_id: "tenant_1" });

    await POST(req, { params: Promise.resolve({ path: ["feedback", "record-outcome"] }) });

    expect(forwardedBody(fetchMock)).toEqual({
      operator_id: "operator_7",
      customer_id: "tenant_1",
    });
  });

  it("does not stamp a GET", async () => {
    const fetchMock = stubUpstreamFetch();
    const req = new NextRequest("http://localhost/api/bff/x", {
      headers: { "x-tenant-id": "tenant_2", "x-operator-id": SESSION_OPERATOR },
    });

    await GET(req, {
      params: Promise.resolve({ path: ["greenhouses", "gh_1", "channel-mapping", "runs"] }),
    });

    const [, init] = fetchMock.mock.calls[0] as [URL, RequestInit];
    expect(init.body).toBeUndefined();
  });
});

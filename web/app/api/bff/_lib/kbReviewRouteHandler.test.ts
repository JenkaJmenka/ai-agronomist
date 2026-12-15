import { NextRequest, NextResponse } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { UpstreamForwardRequest } from "./forwardToUpstream";
import { createKbReviewHandler, type KbReviewHandlerDeps } from "./kbReviewRouteHandler";

/**
 * KB review BFF gate (ADR-066 section 15.5). Every case injects its deps and
 * a recording `forward`, then asserts on the response status AND on what was
 * (or was not) forwarded — the gate's contract is "nothing reaches the API
 * unless every check passed, and then only with server-chosen headers".
 *
 * `@/auth` and `@/lib/auth/db` are mocked only so importing the handler's
 * defaults does not pull next-auth / pg into the test; no case uses them.
 */
vi.mock("@/auth", () => ({ auth: vi.fn() }));
vi.mock("@/lib/auth/db", () => ({ isKbReviewer: vi.fn() }));

const SESSION_TENANT = "tenant_7";
const SESSION_EMAIL = "  Reviewer@Example.COM ";
const REVIEWER_ID = "reviewer@example.com";
const REVIEW_KEY = "kb-review-key";
const GENERAL_KEY = "general-api-key";

function recordingForward() {
  const calls: UpstreamForwardRequest[] = [];
  const forward = vi.fn(async (request: UpstreamForwardRequest) => {
    calls.push(request);
    return NextResponse.json({ ok: true }, { status: 200 });
  });
  return { forward, calls };
}

function buildHandler(overrides: Partial<KbReviewHandlerDeps> = {}) {
  const recorder = recordingForward();
  const handler = createKbReviewHandler({
    getSession: async () => ({ user: { tenantId: SESSION_TENANT, email: SESSION_EMAIL } }),
    isReviewer: async () => true,
    reviewApiKey: () => REVIEW_KEY,
    forward: recorder.forward,
    ...overrides,
  });
  return { handler, ...recorder };
}

function request(url: string, init?: ConstructorParameters<typeof NextRequest>[1]) {
  return new NextRequest(`http://localhost/api/bff/kb/review/${url}`, init);
}

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.resetModules();
});

describe("createKbReviewHandler", () => {
  it("no session is 401 and nothing is forwarded", async () => {
    const { handler, forward } = buildHandler({ getSession: async () => null });
    const res = await handler(request("chunks"), ["chunks"]);
    expect(res.status).toBe(401);
    expect(await res.json()).toEqual({ detail: "Unauthorized" });
    expect(forward).not.toHaveBeenCalled();
  });

  it("session without email is 401", async () => {
    const { handler, forward } = buildHandler({
      getSession: async () => ({ user: { tenantId: SESSION_TENANT } }),
    });
    const res = await handler(request("chunks"), ["chunks"]);
    expect(res.status).toBe(401);
    expect(forward).not.toHaveBeenCalled();
  });

  it("missing review key is 503 and API_KEY is not used", async () => {
    vi.stubEnv("API_KEY", GENERAL_KEY);
    vi.stubEnv("KB_REVIEW_API_KEY", "");
    for (const reviewApiKey of [() => undefined, () => ""]) {
      const { handler, forward } = buildHandler({ reviewApiKey });
      const res = await handler(request("chunks"), ["chunks"]);
      expect(res.status).toBe(503);
      expect(await res.json()).toEqual({ detail: "Knowledge-base review is not configured" });
      expect(forward).not.toHaveBeenCalled();
    }
  });

  it("non-reviewer is 403 and nothing is forwarded", async () => {
    const isReviewer = vi.fn(async () => false);
    const { handler, forward } = buildHandler({ isReviewer });
    const res = await handler(request("chunks"), ["chunks"]);
    expect(res.status).toBe(403);
    expect(await res.json()).toEqual({ detail: "Reviewer role required" });
    expect(isReviewer).toHaveBeenCalledWith(REVIEWER_ID);
    expect(forward).not.toHaveBeenCalled();
  });

  it("reviewer lookup failure is 503 and nothing is forwarded", async () => {
    const { handler, forward } = buildHandler({
      isReviewer: async () => {
        throw new Error("db down");
      },
    });
    const res = await handler(request("chunks"), ["chunks"]);
    expect(res.status).toBe(503);
    expect(forward).not.toHaveBeenCalled();
  });

  it("reviewer GET is forwarded to kb/review/<path> with the review key, the session tenant and X-Reviewer-Id", async () => {
    vi.stubEnv("API_KEY", GENERAL_KEY);
    const { handler, calls } = buildHandler();
    const res = await handler(request("chunks/c1?status=unreviewed"), ["chunks", "c1"]);
    expect(res.status).toBe(200);
    expect(calls).toHaveLength(1);
    const call = calls[0];
    expect(call.method).toBe("GET");
    expect(call.apiPath).toBe("kb/review/chunks/c1");
    expect(call.apiKey).toBe(REVIEW_KEY);
    expect(call.tenantId).toBe(SESSION_TENANT);
    expect(call.profilePhase).toBe("bff.kbReview");
    expect(call.headers?.get("x-reviewer-id")).toBe(REVIEWER_ID);
    expect(call.body).toBeUndefined();
    const params = new URLSearchParams(call.search);
    expect(params.get("status")).toBe("unreviewed");
    expect(params.get("tenant_id")).toBe(SESSION_TENANT);
  });

  it("tenant_id in the query is overwritten and added when absent", async () => {
    const { handler, calls } = buildHandler();
    const withTenant = await handler(request("chunks?tenant_id=evil&x=1"), ["chunks"]);
    const without = await handler(request("chunks"), ["chunks"]);
    expect(withTenant.status).toBe(200);
    expect(without.status).toBe(200);
    expect(calls).toHaveLength(2);
    const first = new URLSearchParams(calls[0].search);
    expect(first.getAll("tenant_id")).toEqual([SESSION_TENANT]);
    expect(first.get("x")).toBe("1");
    expect(new URLSearchParams(calls[1].search).getAll("tenant_id")).toEqual([SESSION_TENANT]);
  });

  it("client x-reviewer-id and x-api-key are not forwarded", async () => {
    const { handler, calls } = buildHandler();
    const res = await handler(
      request("chunks", {
        headers: {
          accept: "application/json",
          "x-reviewer-id": "attacker@example.com",
          "x-api-key": "client-key",
          "x-tenant-id": "tenant_evil",
          cookie: "session=abc",
        },
      }),
      ["chunks"],
    );
    expect(res.status).toBe(200);
    expect(calls).toHaveLength(1);
    const headers = calls[0].headers ?? new Headers();
    expect(headers.get("x-reviewer-id")).toBe(REVIEWER_ID);
    expect(headers.get("x-api-key")).toBeNull();
    expect(headers.get("x-tenant-id")).toBeNull();
    expect(headers.get("cookie")).toBeNull();
    expect(headers.get("accept")).toBe("application/json");
    const values = [...headers.values()].join(" ");
    expect(values).not.toContain("attacker@example.com");
    expect(values).not.toContain("client-key");
    expect(calls[0].apiKey).toBe(REVIEW_KEY);
  });

  it("JSON body tenant_id is overwritten", async () => {
    const { handler, calls } = buildHandler();
    const res = await handler(
      request("chunks/c1/approve", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ tenant_id: "tenant_evil", note: "ok" }),
      }),
      ["chunks", "c1", "approve"],
    );
    expect(res.status).toBe(200);
    expect(calls).toHaveLength(1);
    expect(calls[0].method).toBe("POST");
    expect(calls[0].headers?.get("content-type")).toBe("application/json");
    expect(JSON.parse(String(calls[0].body))).toEqual({ tenant_id: SESSION_TENANT, note: "ok" });
  });

  it("PUT and DELETE are 405", async () => {
    const getSession = vi.fn(async () => ({
      user: { tenantId: SESSION_TENANT, email: SESSION_EMAIL },
    }));
    const { handler, forward } = buildHandler({ getSession });
    for (const method of ["PUT", "DELETE"]) {
      const res = await handler(request("chunks/c1", { method }), ["chunks", "c1"]);
      expect(res.status).toBe(405);
    }
    expect(forward).not.toHaveBeenCalled();
    expect(getSession).not.toHaveBeenCalled();
  });

  it("dot segments are refused", async () => {
    const { handler, forward } = buildHandler();
    for (const path of [["..", "admin"], ["chunks", "."], ["chunks", ""], []]) {
      const res = await handler(request("x"), path);
      expect(res.status).toBe(404);
    }
    expect(forward).not.toHaveBeenCalled();
  });

  it("encoded separators and dot forms are refused and nothing is forwarded", async () => {
    const { handler, forward } = buildHandler();
    for (const path of [
      ["../../health"],
      ["chunks", "..\\..\\x"],
      ["%2e%2e", "admin"],
      ["chunks", ".\n."],
      ["chunks", "a.b"],
    ]) {
      const res = await handler(request("x"), path);
      expect(res.status).toBe(404);
    }
    expect(forward).not.toHaveBeenCalled();
  });

  it("the default review key comes from KB_REVIEW_API_KEY and never from API_KEY", async () => {
    const recorder = recordingForward();
    // No `reviewApiKey` key at all: the module's default dependency runs.
    const handler = createKbReviewHandler({
      getSession: async () => ({ user: { tenantId: SESSION_TENANT, email: SESSION_EMAIL } }),
      isReviewer: async () => true,
      forward: recorder.forward,
    });

    vi.stubEnv("API_KEY", GENERAL_KEY);
    vi.stubEnv("KB_REVIEW_API_KEY", "");
    const missing = await handler(request("chunks"), ["chunks"]);
    expect(missing.status).toBe(503);
    expect(await missing.json()).toEqual({ detail: "Knowledge-base review is not configured" });
    expect(recorder.forward).not.toHaveBeenCalled();

    // Unset (not just empty): the one state where a `??` fallback would hand
    // the general API_KEY to the review API.
    vi.stubEnv("KB_REVIEW_API_KEY", undefined);
    expect(process.env.KB_REVIEW_API_KEY).toBeUndefined();
    expect("KB_REVIEW_API_KEY" in process.env).toBe(false);
    const unset = await handler(request("chunks"), ["chunks"]);
    expect(unset.status).toBe(503);
    expect(await unset.json()).toEqual({ detail: "Knowledge-base review is not configured" });
    expect(recorder.forward).not.toHaveBeenCalled();

    vi.stubEnv("KB_REVIEW_API_KEY", REVIEW_KEY);
    const res = await handler(request("chunks"), ["chunks"]);
    expect(res.status).toBe(200);
    expect(recorder.forward).toHaveBeenCalledTimes(1);
    expect(recorder.calls[0].apiKey).toBe(REVIEW_KEY);
    expect(recorder.calls[0].apiKey).not.toBe(GENERAL_KEY);
  });

  it("a failed reviewer lookup logs the error name and code and no secret", async () => {
    const errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    try {
      const connection = "postgres://user:s3cret@db.internal/auth";
      const thrown = Object.assign(
        new Error(`lookup of ${SESSION_EMAIL.trim()} / ${REVIEWER_ID} failed on ${connection}`),
        { code: "42P01", input: connection },
      );
      const { handler, forward } = buildHandler({
        isReviewer: async () => {
          throw thrown;
        },
      });
      const res = await handler(request("chunks"), ["chunks"]);
      expect(res.status).toBe(503);
      expect(await res.json()).toEqual({ detail: "Reviewer lookup unavailable" });
      expect(forward).not.toHaveBeenCalled();
      expect(errorSpy).toHaveBeenCalledTimes(1);

      const args = errorSpy.mock.calls[0];
      const text = args.map((arg) => `${String(arg)} ${JSON.stringify(arg)}`).join(" ");
      expect(text).toContain("kbReview: reviewer lookup failed");
      expect(text).toContain("Error");
      expect(text).toContain("42P01");
      for (const secret of [
        "s3cret",
        "postgres://",
        "db.internal",
        REVIEWER_ID,
        "Reviewer@Example.COM",
      ]) {
        expect(text).not.toContain(secret);
      }
      for (const arg of args) {
        expect(arg).not.toBeInstanceOf(Error);
      }

      errorSpy.mockClear();
      const badCode = buildHandler({
        isReviewer: async () => {
          throw Object.assign(new Error("x"), { code: "bad code; drop" });
        },
      });
      const second = await badCode.handler(request("chunks"), ["chunks"]);
      expect(second.status).toBe(503);
      expect(errorSpy).toHaveBeenCalledTimes(1);
      const secondText = errorSpy.mock.calls[0]
        .map((arg) => `${String(arg)} ${JSON.stringify(arg)}`)
        .join(" ");
      expect(secondText).toContain("kbReview: reviewer lookup failed");
      expect(secondText).not.toContain("bad code; drop");
    } finally {
      errorSpy.mockRestore();
    }
  });

  it("a successful review call logs no error", async () => {
    const errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    try {
      const { handler, calls } = buildHandler();
      const res = await handler(request("chunks"), ["chunks"]);
      expect(res.status).toBe(200);
      expect(calls).toHaveLength(1);
      expect(errorSpy).not.toHaveBeenCalled();
    } finally {
      errorSpy.mockRestore();
    }
  });
});

describe("forwardToUpstream", () => {
  it("forwardToUpstream uses apiKey when given and API_KEY otherwise", async () => {
    vi.stubEnv("API_KEY", GENERAL_KEY);
    vi.resetModules();
    const fetchMock = vi.fn(async () => new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    const { forwardToUpstream } = await import("./forwardToUpstream");

    await forwardToUpstream({
      method: "GET",
      apiPath: "kb/review/chunks",
      tenantId: "t",
      profilePhase: "p",
      apiKey: REVIEW_KEY,
    });
    await forwardToUpstream({ method: "GET", apiPath: "health", tenantId: "t", profilePhase: "p" });

    expect(fetchMock).toHaveBeenCalledTimes(2);
    const keys = fetchMock.mock.calls.map((call) => {
      const init = (call as unknown as [URL, RequestInit])[1];
      return new Headers(init.headers).get("x-api-key");
    });
    expect(keys).toEqual([REVIEW_KEY, GENERAL_KEY]);
  });
});

import { afterEach, describe, expect, it, vi } from "vitest";

import {
  createRegimePeriod,
  deleteRegimePeriod,
  fetchRegimePeriods,
  updateRegimePeriod,
} from "@/features/configuration/api/regimePeriods";

const ITEM = {
  id: "p-1",
  kind: "empty",
  start_date: "2025-01-05",
  end_date: "2025-01-20",
  created_at: "2026-12-01T00:00:00Z",
  updated_at: "2026-12-01T00:00:00Z",
};

function mockFetch(status: number, body: unknown) {
  const fn = vi.fn(
    async () =>
      new Response(body === undefined ? null : JSON.stringify(body), {
        status,
        headers: { "Content-Type": "application/json" },
      }),
  );
  vi.stubGlobal("fetch", fn);
  return fn;
}

function call(fn: ReturnType<typeof mockFetch>, index = 0): [string, RequestInit | undefined] {
  return fn.mock.calls[index] as unknown as [string, RequestInit | undefined];
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("regime periods api", () => {
  it("parses the list", async () => {
    const fn = mockFetch(200, {
      tenant_id: "t1",
      greenhouse_id: "gh_A",
      periods: [ITEM, { ...ITEM, id: "p-2", kind: "no_crop", end_date: null }],
    });
    const result = await fetchRegimePeriods({ tenant: "t1", gh: "gh_A" });
    expect(call(fn)[0]).toBe("/api/bff/greenhouses/gh_A/regime-periods?tenant_id=t1");
    expect(result.periods.map((p) => [p.id, p.kind, p.end_date])).toEqual([
      ["p-1", "empty", "2025-01-20"],
      ["p-2", "no_crop", null],
    ]);
  });

  it("posts a new period with a null end for an open period", async () => {
    const fn = mockFetch(201, { ...ITEM, end_date: null });
    await createRegimePeriod({
      tenant: "t1",
      gh: "gh_A",
      input: { kind: "no_crop", start_date: "2025-03-01", end_date: null },
    });
    const [url, init] = call(fn);
    expect(url).toBe("/api/bff/greenhouses/gh_A/regime-periods");
    expect(init?.method).toBe("POST");
    const sent = JSON.parse(String(init?.body));
    expect(sent).toEqual({
      tenant_id: "t1",
      kind: "no_crop",
      start_date: "2025-03-01",
      end_date: null,
    });
    expect("end_date" in sent).toBe(true);
  });

  it("puts an edit to the period id", async () => {
    const fn = mockFetch(200, ITEM);
    await updateRegimePeriod({
      tenant: "t1",
      gh: "gh_A",
      id: "p-1",
      input: { kind: "empty", start_date: "2025-01-05", end_date: "2025-01-25" },
    });
    const [url, init] = call(fn);
    expect(url).toBe("/api/bff/greenhouses/gh_A/regime-periods/p-1");
    expect(init?.method).toBe("PUT");
    expect(JSON.parse(String(init?.body))).toEqual({
      tenant_id: "t1",
      kind: "empty",
      start_date: "2025-01-05",
      end_date: "2025-01-25",
    });
  });

  it("deletes by id", async () => {
    const fn = mockFetch(204, undefined);
    await deleteRegimePeriod({ tenant: "t1", gh: "gh_A", id: "p-1" });
    const [url, init] = call(fn);
    expect(url).toBe("/api/bff/greenhouses/gh_A/regime-periods/p-1?tenant_id=t1");
    expect(init?.method).toBe("DELETE");
  });

  it("throws the server message on 409", async () => {
    const message = "regime_period_overlap: overlaps period p-9 (empty, 2025-01-01 to 2025-01-31)";
    mockFetch(409, { message, request_id: "r-1" });
    await expect(create()).rejects.toThrow(message);
  });

  it("falls back to detail when there is no message", async () => {
    mockFetch(409, { detail: "x" });
    await expect(create()).rejects.toThrow(/^x$/);
  });

  it("prefers message when both are sent", async () => {
    mockFetch(409, { message: "from message", detail: "from detail" });
    const error = await create().catch((e: unknown) => e);
    expect(error).toBeInstanceOf(Error);
    expect((error as Error).message).toBe("from message");
  });

  it("gives the status when neither is a string", async () => {
    mockFetch(409, { message: 42, request_id: "r-2" });
    await expect(create()).rejects.toThrow(/^Request failed \(409\)$/);

    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response("<html>Bad Gateway</html>", { status: 502 })),
    );
    await expect(create()).rejects.toThrow(/^Request failed \(502\)$/);
  });
});

function create() {
  return createRegimePeriod({
    tenant: "t1",
    gh: "gh_A",
    input: { kind: "empty", start_date: "2025-01-10", end_date: null },
  });
}

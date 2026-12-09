import { afterEach, describe, expect, it, vi } from "vitest";

import {
  ExplanationHttpError,
  fetchEpisodeExplanation,
} from "@/features/anomalies/api/explanation";

afterEach(() => vi.unstubAllGlobals());

function stubFetch(status: number, body: unknown = {}) {
  const fn = vi.fn(async (_url: string) => new Response(JSON.stringify(body), { status }));
  vi.stubGlobal("fetch", fn);
  return fn;
}

describe("fetchEpisodeExplanation", () => {
  it("sends the scope as tenant_id and greenhouse_id", async () => {
    const fn = stubFetch(200, { episode_id: "e1", status: "pending" });
    await fetchEpisodeExplanation("rec-1", { tenant: "tenant_7", gh: "gh_B" });
    expect(fn).toHaveBeenCalledTimes(1);
    const url = new URL(String(fn.mock.calls[0]?.[0]), "http://localhost");
    expect(url.pathname).toBe("/api/bff/anomalies/episodes/rec-1/explanation");
    expect(url.searchParams.get("tenant_id")).toBe("tenant_7");
    expect(url.searchParams.get("greenhouse_id")).toBe("gh_B");
  });

  it("encodes the record id in the path", async () => {
    const fn = stubFetch(404);
    await fetchEpisodeExplanation("a/b", { tenant: "t", gh: "g" });
    expect(String(fn.mock.calls[0]?.[0])).toContain("/episodes/a%2Fb/explanation?");
  });

  it("resolves to null on 404", async () => {
    stubFetch(404);
    await expect(fetchEpisodeExplanation("rec-1", { tenant: "t", gh: "g" })).resolves.toBeNull();
  });

  it("rejects on 500", async () => {
    stubFetch(500);
    const err: unknown = await fetchEpisodeExplanation("rec-1", { tenant: "t", gh: "g" }).catch(
      (e: unknown) => e,
    );
    expect(err).toBeInstanceOf(ExplanationHttpError);
    expect((err as ExplanationHttpError).status).toBe(500);
    expect((err as ExplanationHttpError).message).toMatch(/500/);
  });

  it("rejects with a non-HTTP error when a 200 body fails the schema", async () => {
    stubFetch(200, { episode_id: "e1", status: "bogus" });
    const err: unknown = await fetchEpisodeExplanation("rec-1", { tenant: "t", gh: "g" }).catch(
      (e: unknown) => e,
    );
    expect(err).toBeInstanceOf(Error);
    expect(err).not.toBeInstanceOf(ExplanationHttpError);
  });
});

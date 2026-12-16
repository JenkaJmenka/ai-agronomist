import { afterEach, describe, expect, it, vi } from "vitest";

import { fetchEpisodeSpans } from "@/features/anomalies/api/episodeSpans";

const PARAMS = {
  tenant: "tenant_1",
  gh: "gh_A",
  start: "2026-06-01T00:00:00+00:00",
  end: "2026-06-08T00:00:00+00:00",
  threshold: 0.5,
};

function spanPayload(overrides: Record<string, unknown> = {}) {
  return {
    episode_id: "ep-1",
    record_id: "rec-1",
    channel: "ch_x",
    detector: "det_a",
    start_ts: "2026-06-01T00:00:00+00:00",
    end_ts: "2026-06-01T01:00:00+00:00",
    verdict: "unclear",
    ...overrides,
  };
}

function mockFetch(status: number, body: unknown) {
  const fn = vi
    .fn()
    .mockResolvedValue({ ok: status >= 200 && status < 300, status, json: async () => body });
  vi.stubGlobal("fetch", fn);
  return fn;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("fetchEpisodeSpans", () => {
  it("GETs the spans path with the five window parameters", async () => {
    const fn = mockFetch(200, { spans: [], span_count: 0, truncated: false, threshold: 0.5 });
    await fetchEpisodeSpans(PARAMS);
    expect(fn).toHaveBeenCalledTimes(1);
    const url = new URL(String(fn.mock.calls[0]?.[0]), "http://localhost");
    expect(url.pathname).toBe("/api/bff/anomalies/episodes/spans");
    expect(Object.fromEntries(url.searchParams)).toEqual({
      tenant_id: "tenant_1",
      greenhouse_id: "gh_A",
      start: "2026-06-01T00:00:00+00:00",
      end: "2026-06-08T00:00:00+00:00",
      threshold: "0.5",
    });
  });

  it("throws on a 500", async () => {
    mockFetch(500, { detail: "boom" });
    await expect(fetchEpisodeSpans(PARAMS)).rejects.toThrow("500");
  });

  it("throws on an unknown verdict value instead of reading it as not reviewed", async () => {
    mockFetch(200, {
      spans: [spanPayload({ verdict: "maybe" })],
      span_count: 1,
      truncated: false,
      threshold: 0.5,
    });
    await expect(fetchEpisodeSpans(PARAMS)).rejects.toThrow();
  });

  it("parses a valid body, folding a missing verdict and record_id into null", async () => {
    const missing = spanPayload({ episode_id: "ep-2" });
    delete (missing as Record<string, unknown>).verdict;
    delete (missing as Record<string, unknown>).record_id;
    mockFetch(200, {
      spans: [
        spanPayload(),
        missing,
        spanPayload({ episode_id: "ep-3", verdict: null, record_id: null }),
      ],
      span_count: 3,
      truncated: true,
      threshold: 0.7,
    });
    const result = await fetchEpisodeSpans(PARAMS);
    expect(result.spanCount).toBe(3);
    expect(result.truncated).toBe(true);
    expect(result.threshold).toBe(0.7);
    expect(result.spans.map((s) => [s.episode_id, s.verdict, s.record_id])).toEqual([
      ["ep-1", "unclear", "rec-1"],
      ["ep-2", null, null],
      ["ep-3", null, null],
    ]);
    expect(result.spans[0]).toMatchObject({
      channel: "ch_x",
      detector: "det_a",
      start_ts: "2026-06-01T00:00:00+00:00",
      end_ts: "2026-06-01T01:00:00+00:00",
    });
  });
});

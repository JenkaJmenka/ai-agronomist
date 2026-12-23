import { afterEach, describe, expect, it, vi } from "vitest";

import {
  fetchDetectorEvidence,
  fetchDetectorSeries,
} from "@/features/anomalies/api/detectorEvidence";

// A made-up detector id and made-up channel keys: parsing must not depend on real ones.
const PAIR_RESPONSE = {
  episode_id: "rec-9",
  available: true,
  reason: null,
  detector_id: "zz_made_up_check",
  binding_key: "probe_a|probe_b",
  mode: "alert",
  channels: ["probe_a", "probe_b"],
  onset_ts: "2026-03-01T00:00:00Z",
  detected_ts: "2026-03-01T01:00:00Z",
  end_ts: "2026-03-01T05:00:00Z",
  is_ongoing: false,
  duration_hours: 5,
  sample_count: 60,
  pair: {
    residual_mean: 2.4567,
    clean_band_median: 0.5,
    clean_band_scale: 0.25,
    share_beyond_k: 0.83,
    k: 4,
    window_minutes: 90,
    regime: "day",
    // season and calibration left out: they fold to null.
  },
  facts: { min_hours: 3, flat: true, label: "x" },
  residual_description: "probe a − probe b",
  has_difference_view: true,
};

const UNAVAILABLE_RESPONSE = {
  episode_id: "rec-9",
  available: false,
  reason: "no_site_detector_episode",
};

let urls: string[] = [];

function respond(status: number, body?: unknown) {
  urls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      urls.push(String(input));
      return new Response(body === undefined ? null : JSON.stringify(body), { status });
    }),
  );
}

const SCOPE = { tenant: "tenant_x", gh: "gh_y" };

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("detectorEvidence api", () => {
  it("parses a pair evidence response", async () => {
    respond(200, PAIR_RESPONSE);
    const evidence = await fetchDetectorEvidence("rec-9", SCOPE);
    expect(evidence?.available).toBe(true);
    expect(evidence?.detector_id).toBe("zz_made_up_check");
    expect(evidence?.pair).toEqual({
      residual_mean: 2.4567,
      clean_band_median: 0.5,
      clean_band_scale: 0.25,
      share_beyond_k: 0.83,
      k: 4,
      window_minutes: 90,
      regime: "day",
      season: null,
      calibration: null,
    });
    expect(evidence?.facts).toEqual({ min_hours: 3, flat: true, label: "x" });
    expect(evidence?.residual_description).toBe("probe a − probe b");
    expect(evidence?.sample_count).toBe(60);
    expect(urls[0]).toBe(
      "/api/bff/anomalies/episodes/rec-9/detector-evidence?tenant_id=tenant_x&greenhouse_id=gh_y",
    );
  });

  it("parses an unavailable response", async () => {
    respond(200, UNAVAILABLE_RESPONSE);
    const evidence = await fetchDetectorEvidence("rec-9", SCOPE);
    expect(evidence).not.toBeNull();
    expect(evidence?.available).toBe(false);
    expect(evidence?.reason).toBe("no_site_detector_episode");
    expect(evidence?.pair).toBeNull();
    expect(evidence?.facts).toEqual({});
    expect(evidence?.sample_count).toBeNull();
    expect(evidence?.duration_hours).toBeNull();
    expect(evidence?.channels).toEqual([]);
  });

  it("returns null on 404 and throws on 500", async () => {
    respond(404, { detail: "Episode not found" });
    await expect(fetchDetectorEvidence("rec-9", SCOPE)).resolves.toBeNull();
    await expect(fetchDetectorSeries("rec-9", SCOPE)).resolves.toBeNull();

    respond(500, { detail: "boom" });
    await expect(fetchDetectorEvidence("rec-9", SCOPE)).rejects.toThrow("500");
    await expect(fetchDetectorSeries("rec-9", SCOPE)).rejects.toThrow("500");
  });

  it("sends start and end only when both are given", async () => {
    const series = {
      episode_id: "rec-9",
      available: true,
      detector_id: "zz_made_up_check",
      channels: ["probe_a", "probe_b"],
      k: 4,
      points: [{ ts: "2026-03-01T00:00:00Z", residual: 1.5, centre: 0.5, lower: -0.5 }],
    };
    respond(200, series);

    const both = await fetchDetectorSeries("rec 9", {
      ...SCOPE,
      start: "2026-03-01T00:00:00Z",
      end: "2026-03-02T00:00:00Z",
    });
    await fetchDetectorSeries("rec 9", { ...SCOPE, start: "2026-03-01T00:00:00Z" });
    await fetchDetectorSeries("rec 9", { ...SCOPE, end: "2026-03-02T00:00:00Z" });
    await fetchDetectorSeries("rec 9", SCOPE);

    const params = urls.map((url) => new URL(url, "http://local").searchParams);
    expect(urls[0]).toContain("/api/bff/anomalies/episodes/rec%209/detector-series?");
    expect(params[0]?.get("tenant_id")).toBe("tenant_x");
    expect(params[0]?.get("greenhouse_id")).toBe("gh_y");
    expect(params[0]?.get("start")).toBe("2026-03-01T00:00:00Z");
    expect(params[0]?.get("end")).toBe("2026-03-02T00:00:00Z");
    for (const only of params.slice(1)) {
      expect(only.has("start")).toBe(false);
      expect(only.has("end")).toBe(false);
      expect(only.get("tenant_id")).toBe("tenant_x");
    }
    expect(both?.points).toEqual([
      { ts: "2026-03-01T00:00:00Z", residual: 1.5, centre: 0.5, lower: -0.5, upper: null },
    ]);
  });
});

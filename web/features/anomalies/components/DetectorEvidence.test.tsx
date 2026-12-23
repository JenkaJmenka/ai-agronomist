import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { DetectorEvidence } from "@/features/anomalies/components/DetectorEvidence";

vi.mock("@/lib/useScope", () => ({ useScope: () => ({ tenant: "tenant_t", gh: "gh_g" }) }));

// Made-up detector ids and channel keys: the component must not know real ones.
const PAIR = {
  episode_id: "rec-1",
  available: true,
  reason: null,
  detector_id: "zz_made_up_check",
  binding_key: "probe_a|probe_b",
  mode: "alert",
  channels: ["probe_a", "probe_b"],
  duration_hours: null,
  sample_count: null,
  pair: {
    residual_mean: 2.4567,
    clean_band_median: 0.5,
    clean_band_scale: 0.25,
    share_beyond_k: 0.83,
    k: 4,
    window_minutes: 90,
    regime: "night",
    season: null,
    calibration: "cal-2026-02",
  },
  facts: {},
  residual_description: "probe a − probe b",
  has_difference_view: true,
};

const FACTS_ONLY = {
  episode_id: "rec-2",
  available: true,
  reason: null,
  detector_id: "qq_flatline_probe",
  channels: ["probe_c"],
  duration_hours: 7.25,
  sample_count: 88,
  pair: null,
  facts: { zeta_level: 21.33333, alpha_spread: 0.02, is_wide: false, note: "kept" },
  residual_description: null,
  has_difference_view: false,
};

type Answer = { status: number; body?: unknown } | "never";

let urls: string[] = [];

function answer(reply: Answer) {
  urls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      urls.push(String(input));
      if (reply === "never") return new Promise<Response>(() => {});
      return new Response(reply.body === undefined ? null : JSON.stringify(reply.body), {
        status: reply.status,
      });
    }),
  );
}

function renderEvidence(recordId = "rec-1") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <DetectorEvidence recordId={recordId} />
    </QueryClientProvider>,
  );
}

function text(testId: string): string {
  return screen.getByTestId(testId).textContent ?? "";
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("DetectorEvidence", () => {
  it("shows residual, clean band, alert limits and share beyond k for a pair episode", async () => {
    answer({ status: 200, body: PAIR });
    renderEvidence();
    const pair = await screen.findByTestId("detector-evidence-pair");
    expect(screen.getByRole("heading", { name: "Detector evidence" })).toBeTruthy();
    expect(text("evidence-residual-mean")).toBe("2.457");
    expect(text("evidence-clean-band")).toBe("0.5 ± 0.25");
    expect(text("evidence-alert-limits")).toBe("-0.5 to 1.5 (k = 4)");
    expect(text("evidence-share-beyond-k")).toBe("83%");
    expect(text("evidence-window")).toBe("90 min");
    const all = pair.textContent ?? "";
    expect(all).toContain("Differenceprobe a − probe b");
    expect(all).toContain("Regimenight");
    expect(all).toContain("Calibrationcal-2026-02");
    expect(all).not.toContain("Season");
    // No facts and no sample count or duration: the facts list is left out.
    expect(screen.queryByTestId("detector-evidence-facts")).toBeNull();
    expect(screen.queryByTestId("detector-evidence-empty")).toBeNull();
  });

  it("leaves the alert limits out when k is missing", async () => {
    answer({ status: 200, body: { ...PAIR, pair: { ...PAIR.pair, k: null } } });
    renderEvidence();
    expect(await screen.findByTestId("evidence-clean-band")).toBeTruthy();
    expect(screen.queryByTestId("evidence-alert-limits")).toBeNull();
  });

  it("shows the generic facts of an episode without a pair block", async () => {
    answer({ status: 200, body: FACTS_ONLY });
    renderEvidence("rec-2");
    const facts = await screen.findByTestId("detector-evidence-facts");
    expect(screen.queryByTestId("detector-evidence-pair")).toBeNull();
    const terms = Array.from(facts.querySelectorAll("dt")).map((dt) => dt.textContent);
    const values = Array.from(facts.querySelectorAll("dd")).map((dd) => dd.textContent);
    // Keys in sorted order, labelled without a lookup table; then samples and duration.
    expect(terms).toEqual(["Alpha spread", "Is wide", "Note", "Zeta level", "Samples", "Duration"]);
    expect(values).toEqual(["0.02", "no", "kept", "21.333", "88", "7.25 h"]);
  });

  it("renders the same for a made-up detector id", async () => {
    answer({ status: 200, body: PAIR });
    const first = renderEvidence();
    await screen.findByTestId("detector-evidence-pair");
    const firstText = text("detector-evidence");
    first.unmount();

    answer({ status: 200, body: { ...PAIR, detector_id: "xx_other_invented_kind" } });
    renderEvidence();
    await screen.findByTestId("detector-evidence-pair");
    expect(text("detector-evidence")).toBe(firstText);
    expect(firstText).toContain("-0.5 to 1.5 (k = 4)");
  });

  it("shows the empty text when no evidence is stored", async () => {
    answer({
      status: 200,
      body: { episode_id: "rec-1", available: false, reason: "no_site_detector_episode" },
    });
    const first = renderEvidence();
    expect((await screen.findByTestId("detector-evidence-empty")).textContent).toBe(
      "No detector evidence is stored for this episode.",
    );
    expect(screen.queryByTestId("detector-evidence-pair")).toBeNull();
    first.unmount();

    // A 404 (unknown episode) reads the same.
    answer({ status: 404, body: { detail: "not found" } });
    renderEvidence();
    expect((await screen.findByTestId("detector-evidence-empty")).textContent).toBe(
      "No detector evidence is stored for this episode.",
    );
    expect(screen.queryByTestId("detector-evidence-error")).toBeNull();
  });

  it("shows loading and error states", async () => {
    answer("never");
    const first = renderEvidence();
    expect(screen.getByTestId("detector-evidence-loading")).toBeTruthy();
    expect(screen.queryByTestId("detector-evidence-empty")).toBeNull();
    first.unmount();

    answer({ status: 500, body: { detail: "boom" } });
    renderEvidence();
    const error = await screen.findByTestId("detector-evidence-error");
    expect(error.getAttribute("role")).toBe("alert");
    expect(error.textContent).toBe("Could not load the detector evidence.");
    expect(screen.queryByTestId("detector-evidence-loading")).toBeNull();
  });

  it("requests the evidence of the given record id for the current tenant and greenhouse", async () => {
    answer({ status: 200, body: PAIR });
    renderEvidence("rec/42");
    await screen.findByTestId("detector-evidence-pair");
    expect(urls).toEqual([
      "/api/bff/anomalies/episodes/rec%2F42/detector-evidence?tenant_id=tenant_t&greenhouse_id=gh_g",
    ]);
  });
});

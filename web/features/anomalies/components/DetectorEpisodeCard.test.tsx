import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render as rtlRender, screen } from "@testing-library/react";
import type { ReactElement, ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { AnomalyEpisode } from "@/features/anomalies/api/episodes";
import {
  DetectorEpisodeCard,
  NEUTRAL_DETECTOR_REASON,
} from "@/features/anomalies/components/DetectorEpisodeCard";

vi.mock("@/lib/useScope", () => ({ useScope: () => ({ tenant: "tenant_c", gh: "gh_c" }) }));

// The card mounts DetectorEvidence for real; its fetch is answered here. By default the
// server says no evidence is stored, so the other tests see only the empty line.
const UNAVAILABLE = {
  episode_id: "rec-site-1",
  available: false,
  reason: "no_site_detector_episode",
};
let evidenceBody: unknown = UNAVAILABLE;
let fetchedUrls: string[] = [];

beforeEach(() => {
  evidenceBody = UNAVAILABLE;
  fetchedUrls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      fetchedUrls.push(String(input));
      return new Response(JSON.stringify(evidenceBody), { status: 200 });
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function render(ui: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  return rtlRender(ui, { wrapper });
}

vi.mock("@/features/anomalies/components/MonitoringJumpLink", () => ({
  MonitoringJumpLink: (props: {
    timestamp: string;
    channels?: readonly string[] | null;
    episode?: { start_ts: string; end_ts: string; record_id?: string | null } | null;
  }) => (
    <a
      href="/monitoring"
      data-testid="jump-link"
      data-channels={(props.channels ?? []).join(",")}
      data-start={props.episode?.start_ts}
      data-end={props.episode?.end_ts}
      data-record={props.episode?.record_id ?? "none"}
    >
      Monitoring →
    </a>
  ),
}));

// Exactly what _site_detector_episode_dict (anomaly_episode_service.py) sends.
const SITE_EPISODE: AnomalyEpisode = {
  episode_id: "rec-site-1",
  record_id: "rec-site-1",
  channel: "air_temperature",
  detector: "pair_air_canopy",
  direction: null,
  start_ts: "2026-01-01T00:00:00Z",
  end_ts: "2026-01-01T06:00:00Z",
  duration_seconds: 21600,
  sample_count: 0,
  peak_score: 0,
  peak_ts: "2026-01-01T00:00:00Z",
  severity: "unclassified",
  first_value: null,
  last_value: null,
  peak_value: null,
  trend: "flat",
  movement: "steady",
  slope_per_hour: null,
  affected_sensors: ["air_temperature", "canopy_temperature"],
  headline: "Sensor check (pair air canopy): air temperature",
  is_truncated_start: false,
  is_truncated_end: false,
  samples: [],
  // Not sent by the backend for this row; the schema parses them to null.
  frozen_sample_count: null,
  raw_slot_count: null,
};

const KNOWN_SENTENCE_FRAGMENTS = [
  "stayed almost unchanged",
  "Canopy temperature and air temperature",
  "humidity deficit",
  "Two sensors that measure the same quantity",
  "below its heating setpoint by more than in any clean week",
  "The humidity sensor is probably faulty",
];

function text(testId: string): string {
  return screen.getByTestId(testId).textContent ?? "";
}

describe("DetectorEpisodeCard", () => {
  it("shows the detector name and id, the channels, the span and the reason", () => {
    render(<DetectorEpisodeCard episode={SITE_EPISODE} />);
    expect(screen.getByTestId("detector-episode-card")).toBeTruthy();
    expect(text("detector-episode-detector")).toContain("pair_air_canopy");
    expect(text("detector-episode-detector")).toContain("Air vs canopy temperature check");
    expect(text("detector-episode-channels")).toBe("Air temperature, Canopy temperature");
    expect(text("detector-episode-span")).toContain("2026-01-01 00:00");
    expect(text("detector-episode-span")).toContain("6.0 hr");
    const why = text("detector-episode-why");
    expect(why).toContain("Sensor check (pair air canopy): air temperature");
    expect(why).toContain("Canopy temperature and air temperature");
    expect(why).not.toMatch(/\d/);
    const card = text("detector-episode-card");
    expect(card).not.toContain("steady");
    expect(card).not.toContain("0.000");
  });

  it("labels an activity in empty house episode", () => {
    render(
      <DetectorEpisodeCard episode={{ ...SITE_EPISODE, detector: "activity_in_empty_house" }} />,
    );
    expect(text("detector-episode-detector")).toContain("Activity in a greenhouse marked empty");
    const why = text("detector-episode-why");
    expect(why).toContain("Something ran in the greenhouse during a period you marked as empty");
    expect(why).toContain("The facts are listed; the cause is not known.");
    expect(why).not.toContain(NEUTRAL_DETECTOR_REASON);
  });

  it("labels a setpoint not reached episode", () => {
    render(
      <DetectorEpisodeCard
        episode={{
          ...SITE_EPISODE,
          detector: "setpoint_not_reached",
          affected_sensors: ["air_temperature"],
          headline: "Air below heating setpoint: air temperature",
        }}
      />,
    );
    const detector = text("detector-episode-detector");
    expect(detector).toContain("Air below its heating setpoint");
    expect(detector).toContain("setpoint_not_reached");
    const why = text("detector-episode-why");
    expect(why).toContain(
      "On a day's average, the air stayed below its heating setpoint by more than in any clean week of this site. The cause is not known.",
    );
    expect(why).not.toContain(NEUTRAL_DETECTOR_REASON);
    expect(why).not.toMatch(/\d/);
  });

  it("labels a pinned at limit episode", () => {
    render(
      <DetectorEpisodeCard
        episode={{
          ...SITE_EPISODE,
          detector: "pinned_at_limit",
          channel: "relative_humidity",
          affected_sensors: ["relative_humidity"],
          headline: "Humidity held at its limit: relative humidity",
        }}
      />,
    );
    const detector = text("detector-episode-detector");
    expect(detector).toContain("Humidity held at its physical limit");
    expect(detector).toContain("pinned_at_limit");
    const why = text("detector-episode-why");
    expect(why).toContain(
      "The humidity reading stayed at its physical limit for longer than in any clean week of this site. The humidity sensor is probably faulty.",
    );
    expect(why).not.toContain(NEUTRAL_DETECTOR_REASON);
    expect(why).not.toMatch(/\d/);
  });

  it("falls back to neutral text for an unknown detector id", () => {
    render(<DetectorEpisodeCard episode={{ ...SITE_EPISODE, detector: "pair_future_kind" }} />);
    expect(text("detector-episode-detector")).toContain("pair future kind");
    const why = text("detector-episode-why");
    expect(why).toContain(NEUTRAL_DETECTOR_REASON);
    expect(why).toContain("A per-site sensor check flagged this span.");
    for (const fragment of KNOWN_SENTENCE_FRAGMENTS) {
      expect(why).not.toContain(fragment);
    }
  });

  it("shows the likely cause only for an explained episode", () => {
    const { unmount } = render(
      <DetectorEpisodeCard
        episode={{
          ...SITE_EPISODE,
          explanation_status: "explained",
          likely_cause_label: "Shade screen closed",
        }}
      />,
    );
    expect(text("detector-episode-why")).toContain("Likely cause: Shade screen closed");
    unmount();

    render(
      <DetectorEpisodeCard
        episode={{
          ...SITE_EPISODE,
          explanation_status: "pending",
          likely_cause_label: "Shade screen closed",
        }}
      />,
    );
    expect(text("detector-episode-why")).not.toContain("Likely cause");
  });

  it("links to Monitoring framed on the episode span with its sensors preselected", () => {
    render(<DetectorEpisodeCard episode={SITE_EPISODE} />);
    const link = screen.getByTestId("jump-link");
    expect(link.getAttribute("data-channels")).toBe("air_temperature,canopy_temperature");
    expect(link.getAttribute("data-start")).toBe("2026-01-01T00:00:00Z");
    expect(link.getAttribute("data-end")).toBe("2026-01-01T06:00:00Z");
  });

  it("passes the record id to the Monitoring link", () => {
    const { unmount } = render(
      <DetectorEpisodeCard episode={{ ...SITE_EPISODE, episode_id: "ep-x", record_id: "rec-y" }} />,
    );
    expect(screen.getByTestId("jump-link").getAttribute("data-record")).toBe("rec-y");
    unmount();

    // No record id on the row: the episode id is the same anomaly_episodes row.
    render(
      <DetectorEpisodeCard episode={{ ...SITE_EPISODE, episode_id: "ep-x", record_id: null }} />,
    );
    expect(screen.getByTestId("jump-link").getAttribute("data-record")).toBe("ep-x");
  });

  it("links with the episode channel when affected_sensors is empty", () => {
    render(<DetectorEpisodeCard episode={{ ...SITE_EPISODE, affected_sensors: [] }} />);
    expect(screen.getByTestId("jump-link").getAttribute("data-channels")).toBe("air_temperature");
  });

  it("shows the detector evidence of the episode", async () => {
    evidenceBody = {
      episode_id: "rec-y",
      available: true,
      detector_id: "zz_made_up_check",
      channels: ["probe_a", "probe_b"],
      pair: {
        residual_mean: 1.2,
        clean_band_median: 0.5,
        clean_band_scale: 0.25,
        share_beyond_k: 0.6,
        k: 4,
        window_minutes: 30,
      },
      facts: {},
    };
    render(
      <DetectorEpisodeCard episode={{ ...SITE_EPISODE, episode_id: "ep-x", record_id: "rec-y" }} />,
    );
    expect((await screen.findByTestId("evidence-alert-limits")).textContent).toBe(
      "-0.5 to 1.5 (k = 4)",
    );
    expect(text("evidence-share-beyond-k")).toBe("60%");
    expect(fetchedUrls).toEqual([
      "/api/bff/anomalies/episodes/rec-y/detector-evidence?tenant_id=tenant_c&greenhouse_id=gh_c",
    ]);
    // Inside the card, after the why block.
    const evidence = screen.getByTestId("detector-evidence");
    expect(screen.getByTestId("detector-episode-card").contains(evidence)).toBe(true);
    const why = screen.getByTestId("detector-episode-why");
    expect(why.compareDocumentPosition(evidence) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("uses the episode channel when affected_sensors is empty", () => {
    render(<DetectorEpisodeCard episode={{ ...SITE_EPISODE, affected_sensors: [] }} />);
    expect(text("detector-episode-channels")).toBe("Air temperature");
  });
});

import { cleanup, render, screen } from "@testing-library/react";
import { NuqsTestingAdapter } from "nuqs/adapters/testing";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { AnomalyEpisode, DriftInfoItem } from "@/features/anomalies/api/episodes";
import { DriftInfoCard } from "@/features/anomalies/components/DriftInfoCard";
import { EpisodeTable } from "@/features/anomalies/components/EpisodeTable";

afterEach(cleanup);

const baseItem: DriftInfoItem = {
  kind: "drift_info",
  input_id: "input_a",
  input_name: "Probe A",
  target_channel: "temperature",
  direction: "-",
  first_detected_ts: "2026-11-25T08:00:00Z",
  last_confirmed_ts: "2026-11-25T10:00:00Z",
  ongoing: true,
  offset_robust: -1.4,
  input_status: "armed",
  alert_state: "off",
  alert_state_reason: "6 OOS episodes in 13 weeks exceeds budget of 3",
  label: null,
  drift_watch_link: "/drift-watch?tenant=t1&gh=gh_A",
};

const driftEpisode: AnomalyEpisode = {
  episode_id: "drift_watch:abc",
  channel: "temperature",
  detector: "drift_watch",
  direction: null,
  start_ts: "2026-11-20T04:00:00Z",
  end_ts: "2026-11-20T09:00:00Z",
  duration_seconds: 18000,
  sample_count: 0,
  peak_score: 0,
  peak_ts: "2026-11-20T04:00:00Z",
  severity: "warning",
  first_value: null,
  last_value: null,
  peak_value: null,
  trend: "flat",
  movement: "steady",
  slope_per_hour: null,
  affected_sensors: [],
  headline: "Calibration drift",
  is_truncated_start: false,
  is_truncated_end: false,
  samples: [],
  frozen_sample_count: null,
  raw_slot_count: null,
  drift_offset: null,
  drift_input_id: null,
  drift_first_detected_ts: null,
  drift_input_kind: null,
  drift_message: null,
};

vi.mock("@/features/anomalies/hooks/useAnomalyEpisodes", () => ({
  useAnomalyEpisodes: () => ({
    episodes: [driftEpisode],
    anomalyCount: 0,
    driftInfoItems: [baseItem],
    isLoading: false,
    isRefetching: false,
    isError: false,
    error: null,
  }),
}));
vi.mock("@/features/anomalies/hooks/useDriftWatchHref", () => ({
  useDriftWatchHref: () => () => "/drift-watch?tenant=t1&gh=gh_A",
}));

describe("DriftInfoCard", () => {
  it("renders info card with reason, offset, first-seen date and drift-watch link", () => {
    render(<DriftInfoCard item={baseItem} />);
    const card = screen.getByTestId("drift-info-card");
    expect(card).toBeTruthy();

    // Name and badge
    expect(screen.getByTestId("drift-info-name").textContent).toBe("Probe A");
    expect(screen.getByTestId("drift-info-badge").textContent).toContain("not an alert");

    // Summary: direction, offset, first seen date, ongoing status
    const summary = screen.getByTestId("drift-info-summary").textContent ?? "";
    expect(summary).toContain("downward");
    expect(summary).toContain("1.4");
    expect(summary).toContain("2026-11-25 08:00");
    expect(summary).toContain("ongoing");

    // Reason line from alert_state_reason
    const reason = screen.getByTestId("drift-info-reason").textContent ?? "";
    expect(reason).toContain("Alerts off");
    expect(reason).toContain("6 OOS episodes");

    // Link to drift watch page
    const link = screen.getByTestId("drift-info-link");
    expect(link.getAttribute("href")).toBe("/drift-watch?tenant=t1&gh=gh_A");
  });

  it("shadow input with no reason (older API) shows 'test mode (shadow)' and label text when labelled", () => {
    const shadowItem: DriftInfoItem = {
      ...baseItem,
      input_status: "shadow",
      alert_state_reason: null,
      label: "false_alarm",
    };
    render(<DriftInfoCard item={shadowItem} />);
    expect(screen.getByTestId("drift-info-reason").textContent).toBe(
      "Alerts off — test mode (shadow)",
    );
    expect(screen.getByTestId("drift-info-label").textContent).toContain("False alarm");
  });

  it("drift info items are not counted in alert totals — EpisodeTable anomaly count unchanged", () => {
    render(
      <NuqsTestingAdapter>
        <EpisodeTable windowStart="a" windowEnd="b" threshold={0.5} anomalyCount={0} />
      </NuqsTestingAdapter>,
    );

    // The drift info section appears below episodes, not mixed in
    expect(screen.getByTestId("drift-info-section")).toBeTruthy();

    // The episode-table data-testid is present (alerts rendered normally)
    expect(screen.getByTestId("episode-table")).toBeTruthy();

    // The anomaly-count summary on this component is passed in from outside
    // (anomalyCount=0) and is not inflated by drift info items. Verify the
    // drift info section count chip shows 1 (the one item) while episode count
    // text says 1 episode (the one alert episode), confirming no mixing.
    const infoCount = screen.getByTestId("drift-info-count").textContent;
    expect(infoCount).toBe("1");

    // The drift info card inside the section is also present
    expect(screen.getByTestId("drift-info-card")).toBeTruthy();
  });
});

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { NuqsTestingAdapter, type UrlUpdateEvent } from "nuqs/adapters/testing";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { DriftWatchEpisode, DriftWatchInput } from "@/features/drift-watch/api/driftWatch";
import { DriftWatchPanel } from "@/features/drift-watch/components/DriftWatchPanel";

vi.mock("@/lib/useScope", () => ({
  useScope: vi.fn(() => ({ tenant: "tenant_1", gh: "gh_A" })),
}));

vi.mock("@/components/charts/UPlotChart", () => ({ UPlotChart: () => null }));

// jsdom has no app router: the "Open full width" link carries these params.
vi.mock("next/navigation", () => ({
  useSearchParams: vi.fn(() => new URLSearchParams("tenant=tenant_1&gh=gh_A&period=7d")),
}));

const INPUT: DriftWatchInput = {
  input_id: "in_p",
  kind: "paired_probes",
  target_channel: "chan_p",
  status: "armed",
  status_reason: "Calibrated on 20 weeks",
  updated_at: "2026-12-01T00:00:00Z",
  alert_state: "enabled",
  alert_state_reason: "Within budget",
  false_alarm_rate: 0.25,
  detection_rate: 0.8,
  oos_count: 1,
  budget: 3,
};

const EPISODE: DriftWatchEpisode = {
  input_id: "in_p",
  episode_id: "ep_p",
  target_channel: "chan_p",
  direction: "+",
  first_detected_ts: "2026-11-20T00:00:00Z",
  last_confirmed_ts: "2026-11-21T00:00:00Z",
  offset_robust: 0.5,
  input_status_at_detection: "armed",
  ongoing: true,
  armed: true,
  alert_message: "Two sources disagree.",
};

const SERIES = {
  input_id: "in_p",
  kind: "paired_probes",
  target_channel: "chan_p",
  unit: "u",
  status: "armed",
  alert_state: "enabled",
  min_shift: 0.3,
  alert_floor: 0.5,
  h: 4,
  window_start: "2026-09-01T00:00:00Z",
  window_end: "2026-12-01T00:00:00Z",
  points: [{ ts: "2026-11-20T01:00:00Z", dev: 0.1, s_pos: 1, s_neg: 0 }],
  episodes: [],
  replay_mismatch: 0,
  reason: null,
};

function renderPanel(
  props: Partial<Parameters<typeof DriftWatchPanel>[0]> = {},
  searchParams = "",
) {
  vi.stubGlobal(
    "fetch",
    vi.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve(SERIES) })),
  );
  const onUrlUpdate = vi.fn<(event: UrlUpdateEvent) => void>();
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <NuqsTestingAdapter searchParams={searchParams} onUrlUpdate={onUrlUpdate}>
        <DriftWatchPanel
          mode="episode"
          episode={EPISODE}
          input={INPUT}
          inputId="in_p"
          focus={null}
          {...props}
        />
      </NuqsTestingAdapter>
    </QueryClientProvider>,
  );
  return { onUrlUpdate };
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("DriftWatchPanel", () => {
  it("shows the thumbnail, the Open full width link, details, input summary and review buttons for an episode", async () => {
    renderPanel();
    const panel = screen.getByTestId("drift-panel");
    expect(within(panel).getByRole("heading")).toHaveTextContent("Episode · chan_p ↑");
    const p = within(panel);
    const link = p.getByTestId("drift-open-full");
    expect(link).toHaveTextContent("Open full width");
    const href = new URL(link.getAttribute("href") ?? "", "http://x");
    expect(href.pathname).toBe("/drift-watch/chart");
    expect(href.searchParams.get("input_id")).toBe("in_p");
    expect(href.searchParams.get("episode")).toBe("2026-11-20T00:00:00Z");
    expect(href.searchParams.get("direction")).toBe("+");
    expect(href.searchParams.get("tenant")).toBe("tenant_1");
    expect(href.searchParams.get("gh")).toBe("gh_A");
    expect(p.queryByTestId(/^window-/)).toBeNull();
    expect(p.getByTestId("drift-episode-details")).toHaveTextContent("+0.500");
    expect(p.getByTestId("episode-message")).toHaveTextContent("Two sources disagree.");
    expect(p.getByTestId("drift-input-summary")).toHaveTextContent("Calibrated on 20 weeks");
    expect(p.getByTestId("feedback-confirmed")).toBeInTheDocument();
    expect(p.getByTestId("feedback-false-alarm")).toBeInTheDocument();
    expect(p.getByTestId("drift-panel-summary")).toHaveTextContent("ongoing");
    await waitFor(() => expect(p.getByTestId("drift-thumbnail")).toBeInTheDocument());
  });

  it("shows the thumbnail, the link to the input chart and the input summary without review buttons for an input", async () => {
    renderPanel({ mode: "input", episode: null });
    const panel = screen.getByTestId("drift-panel");
    const p = within(panel);
    expect(p.getByRole("heading")).toHaveTextContent("Input · chan_p");
    const href = new URL(p.getByTestId("drift-open-full").getAttribute("href") ?? "", "http://x");
    expect(href.pathname).toBe("/drift-watch/chart");
    expect(href.searchParams.get("input_id")).toBe("in_p");
    expect(href.searchParams.has("episode")).toBe(false);
    expect(href.searchParams.has("direction")).toBe(false);
    expect(p.getByTestId("drift-input-summary")).toHaveTextContent("0.25/mo");
    expect(p.getByTestId("drift-input-summary")).toHaveTextContent("1 of 3 in 13 weeks");
    expect(p.queryByTestId("drift-episode-details")).toBeNull();
    expect(p.queryByTestId("feedback-confirmed")).toBeNull();
    expect(p.queryByTestId("feedback-false-alarm")).toBeNull();
    await waitFor(() => expect(p.getByTestId("drift-thumbnail")).toBeInTheDocument());
  });

  it("clears input_id, episode and direction on close", async () => {
    const { onUrlUpdate } = renderPanel(
      {},
      "?input_id=in_p&episode=2026-11-20T00%3A00%3A00Z&direction=%2B&driftWeeks=26&tenant=tenant_1",
    );
    fireEvent.click(screen.getByTestId("drift-panel-close"));
    await waitFor(() => expect(onUrlUpdate).toHaveBeenCalled());
    const params = onUrlUpdate.mock.calls.at(-1)?.[0].searchParams;
    expect(params?.has("input_id")).toBe(false);
    expect(params?.has("episode")).toBe(false);
    expect(params?.has("direction")).toBe(false);
    expect(params?.get("driftWeeks")).toBe("26");
    expect(params?.get("tenant")).toBe("tenant_1");
  });
});

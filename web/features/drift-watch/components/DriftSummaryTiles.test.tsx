import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import type { DriftWatchEpisode, DriftWatchInput } from "@/features/drift-watch/api/driftWatch";
import { DriftSummaryTiles } from "@/features/drift-watch/components/DriftSummaryTiles";

const input = (id: string, status: string, alertState?: string): DriftWatchInput => ({
  input_id: id,
  kind: "paired_probes",
  target_channel: `chan_${id}`,
  status,
  status_reason: "",
  updated_at: "2026-12-01T00:00:00+00:00",
  alert_state: alertState,
});

const episode = (id: string, ongoing: boolean, label: string | null): DriftWatchEpisode => ({
  input_id: "in1",
  episode_id: id,
  target_channel: "chan_in1",
  direction: "+",
  first_detected_ts: "2026-11-01T00:00:00+00:00",
  last_confirmed_ts: "2026-11-02T00:00:00+00:00",
  input_status_at_detection: "armed",
  ongoing,
  armed: true,
  label,
});

const INPUTS = [
  input("a", "armed", "enabled"),
  input("b", "armed", "eligible"),
  input("c", "shadow", "off"),
  input("d", "uncalibrated"),
  input("e", "derived", "enabled"),
];

const EPISODES = [
  episode("e1", true, null),
  episode("e2", false, null),
  episode("e3", false, "confirmed_drift"),
];

function tile(testId: string) {
  return screen.getByTestId(testId);
}

function tileValue(testId: string) {
  return within(tile(testId)).getByTestId("drift-tile-value");
}

afterEach(cleanup);

describe("DriftSummaryTiles", () => {
  it("shows the four tiles with their numbers and captions", () => {
    render(<DriftSummaryTiles inputs={INPUTS} episodes={EPISODES} isLoading={false} />);

    expect(tileValue("drift-tile-ongoing").textContent).toBe("1");
    expect(tile("drift-tile-ongoing").textContent).toContain("Ongoing episodes");

    expect(tileValue("drift-tile-review").textContent).toBe("2");
    expect(tile("drift-tile-review").textContent).toContain("Need review");

    expect(tileValue("drift-tile-inputs").textContent).toBe("5");
    expect(tile("drift-tile-inputs").textContent).toContain(
      "Inputs: armed 2 · shadow 1 · uncalibrated 1 · other 1",
    );

    expect(tileValue("drift-tile-alerts").textContent).toBe("2");
    expect(tile("drift-tile-alerts").textContent).toContain("Alerts enabled, of 5 inputs");

    expect(screen.queryByText(/in the newest/)).toBeNull();
    cleanup();

    render(<DriftSummaryTiles inputs={[]} episodes={[]} isLoading={false} />);
    expect(tile("drift-tile-inputs").textContent).toContain("Inputs: none");
    expect(tileValue("drift-tile-inputs").textContent).toBe("0");
  });

  it("marks a positive ongoing count with the critical token", () => {
    const { unmount } = render(
      <DriftSummaryTiles inputs={INPUTS} episodes={EPISODES} isLoading={false} />,
    );
    expect(tileValue("drift-tile-ongoing").className).toContain("text-sev-critical");
    expect(tileValue("drift-tile-review").className).not.toContain("text-sev-critical");
    unmount();

    render(
      <DriftSummaryTiles
        inputs={INPUTS}
        episodes={[episode("e9", false, null)]}
        isLoading={false}
      />,
    );
    expect(tileValue("drift-tile-ongoing").textContent).toBe("0");
    expect(tileValue("drift-tile-ongoing").className).not.toContain("text-sev-critical");
    expect(tileValue("drift-tile-ongoing").className).toContain("text-text");
  });

  it("says in the newest N episodes when the list is capped", () => {
    render(
      <DriftSummaryTiles inputs={INPUTS} episodes={EPISODES} isLoading={false} episodeLimit={3} />,
    );
    expect(tile("drift-tile-ongoing").textContent).toContain("in the newest 3 episodes");
    expect(tile("drift-tile-review").textContent).toContain("in the newest 3 episodes");
    expect(tile("drift-tile-inputs").textContent).not.toContain("in the newest");
    expect(tile("drift-tile-alerts").textContent).not.toContain("in the newest");
  });

  it("shows skeletons and no numbers while loading", () => {
    render(<DriftSummaryTiles inputs={INPUTS} episodes={EPISODES} isLoading={true} />);
    for (const id of [
      "drift-tile-ongoing",
      "drift-tile-review",
      "drift-tile-inputs",
      "drift-tile-alerts",
    ]) {
      expect(tile(id).querySelector(".animate-pulse")).not.toBeNull();
    }
    expect(screen.queryAllByTestId("drift-tile-value")).toHaveLength(0);
  });
});

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ReviewQueueItem } from "@/features/feedback/api/feedback";
import { ReviewQueue } from "@/features/feedback/components/ReviewQueue";

afterEach(cleanup);

vi.mock("@/features/anomalies/components/MonitoringJumpLink", () => ({
  MonitoringJumpLink: (props: {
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
      Monitoring
    </a>
  ),
}));

vi.mock("@/features/feedback/components/AiReviewPanel", () => ({
  AiReviewPanel: (props: { recordId: string }) => (
    <div data-testid="ai-review-panel" data-record={props.recordId} />
  ),
}));

function episode(overrides: Partial<ReviewQueueItem> = {}): ReviewQueueItem {
  return {
    kind: "episode",
    id: "ep-1",
    tenant_id: "tenant_1",
    greenhouse_id: "gh_1",
    detected_at: "2026-12-01T08:00:00Z",
    end_ts: "2026-12-01T09:30:00Z",
    channel: "air_temperature",
    detector: "range_rule",
    severity: "warning",
    is_ongoing: false,
    ...overrides,
  };
}

const INCIDENT: ReviewQueueItem = {
  kind: "incident",
  id: "inc-1",
  tenant_id: "tenant_1",
  greenhouse_id: "gh_1",
  detected_at: "2026-12-01T07:00:00Z",
  anomaly_score: 0.42,
  fault_type: "spike_fault",
};

function queue(items: ReviewQueueItem[]) {
  return (
    <ReviewQueue items={items} openCount={items.length} onSubmit={vi.fn()} isSubmitting={false} />
  );
}

function renderQueue(items: ReviewQueueItem[]) {
  return render(queue(items));
}

describe("ReviewQueue", () => {
  it("renders no score chip and no 0.000 for an episode without a score", () => {
    renderQueue([episode({ anomaly_score: null }), episode({ id: "ep-2", anomaly_score: 0.5 })]);
    const row = screen.getByTestId("episode-ep-1");
    expect(row.textContent).not.toContain("0.000");
    expect(screen.queryByTestId("score-ep-1")).toBeNull();
    // Control: a scored episode does get its chip, so the query above can see one.
    expect(screen.getByTestId("score-ep-2").textContent).toBe("0.500");
  });

  it("links an episode to Monitoring on its span with its sensors", () => {
    renderQueue([
      episode({
        detector: "pair_air_canopy",
        root_cause_details: { affected_sensors: ["air_temperature", "canopy_temperature"] },
      }),
    ]);
    const link = screen.getByTestId("jump-link");
    expect(link.getAttribute("data-channels")).toBe("air_temperature,canopy_temperature");
    expect(link.getAttribute("data-start")).toBe("2026-12-01T08:00:00Z");
    expect(link.getAttribute("data-end")).toBe("2026-12-01T09:30:00Z");
  });

  it("passes the queue item id to the Monitoring link", () => {
    renderQueue([episode({ id: "ep-77" })]);
    expect(screen.getByTestId("jump-link").getAttribute("data-record")).toBe("ep-77");
  });

  it("falls back to the episode channel for the Monitoring link", () => {
    renderQueue([episode()]);
    expect(screen.getByTestId("jump-link").getAttribute("data-channels")).toBe("air_temperature");
  });

  it("shows the explanation line only when the episode has an explanation status", () => {
    const { unmount } = renderQueue([episode({ explanation_status: null })]);
    expect(screen.queryByTestId("explanation-line")).toBeNull();
    unmount();

    renderQueue([episode({ explanation_status: "unknown" })]);
    const line = screen.getByTestId("explanation-line");
    expect(line.getAttribute("data-status")).toBe("unknown");
    expect(line.textContent).toContain("Cause unknown");
  });

  it("renders incident and episode rows with their own test ids", () => {
    renderQueue([INCIDENT, episode()]);
    expect(screen.getByTestId("incident-inc-1")).toBeTruthy();
    expect(screen.getByTestId("episode-ep-1")).toBeTruthy();
    expect(screen.queryByTestId("episode-inc-1")).toBeNull();
    expect(screen.queryByTestId("incident-ep-1")).toBeNull();
    expect(screen.getByTestId("label-ep-1").textContent).toBe("Label episode");
  });

  it("renders the explicit empty state for an empty queue", () => {
    renderQueue([]);
    expect(screen.getByText(/No open incidents or episodes to review\./)).toBeTruthy();
    expect(screen.queryByTestId("review-queue")).toBeNull();
  });

  it("closes the AI review panel when its episode leaves a non-empty queue", () => {
    const ep1 = episode();
    const ep2 = episode({ id: "ep-2" });
    const { rerender } = renderQueue([ep1, ep2]);
    fireEvent.click(screen.getByTestId("ai-review-open-ep-1"));
    expect(screen.getByTestId("ai-review-panel").getAttribute("data-record")).toBe("ep-1");

    rerender(queue([ep2]));
    expect(screen.queryByTestId("ai-review-panel")).toBeNull();

    // The row coming back does not reopen the panel: the state was cleared.
    rerender(queue([ep1, ep2]));
    expect(screen.queryByTestId("ai-review-panel")).toBeNull();
  });

  it("closes the AI review panel when the queue becomes empty", () => {
    const ep1 = episode();
    const { rerender } = renderQueue([ep1]);
    fireEvent.click(screen.getByTestId("ai-review-open-ep-1"));
    expect(screen.getByTestId("ai-review-panel")).toBeTruthy();

    rerender(queue([]));
    expect(screen.queryByTestId("ai-review-panel")).toBeNull();
    expect(screen.getByText(/No open incidents or episodes to review\./)).toBeTruthy();

    rerender(queue([ep1]));
    expect(screen.queryByTestId("ai-review-panel")).toBeNull();
  });
});

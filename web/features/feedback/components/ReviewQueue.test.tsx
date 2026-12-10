import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ReviewQueueItem } from "@/features/feedback/api/feedback";
import { ReviewQueue } from "@/features/feedback/components/ReviewQueue";

afterEach(cleanup);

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

function renderQueue(items: ReviewQueueItem[]) {
  return render(
    <ReviewQueue items={items} openCount={items.length} onSubmit={vi.fn()} isSubmitting={false} />,
  );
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
});

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AiReviewPanel } from "@/features/feedback/components/AiReviewPanel";

vi.mock("@/lib/useScope", () => ({ useScope: () => ({ tenant: "tenant_1", gh: "gh_1" }) }));

const LABEL = "AI review, not a human agronomist";

const REPEATS = {
  episode_id: "ep-1",
  detector_id: "range_rule",
  channel: "air_temperature",
  window_days: 180,
  window_start: "2026-06-04T08:00:00Z",
  window_end: "2027-05-30T08:00:00Z",
  source: "anomaly_episodes",
  includes_shadow: false,
  same_detector: { count: 2, earlier_count: 1 },
  same_level: null,
  no_level_reason: "detector_gives_no_level",
};

const NO_EVIDENCE = { episode_id: "ep-1", available: false, reason: "no_site_detector_episode" };

const PENDING = { status: 202, body: { episode_id: "ep-1", status: "pending" } };

type Answer = { status: number; body?: unknown } | "never";

interface Routes {
  readonly get: Answer;
  readonly post?: Answer;
  readonly repeats?: Answer;
  readonly evidence?: Answer;
  /** What every GET answers once any POST was made, whatever the POST answered. */
  readonly getAfterPost?: Answer;
}

function stub(routes: Routes) {
  const calls: { method: string; url: string }[] = [];
  let posted = false;
  let postedAny = false;
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    calls.push({ method, url });
    const answer: Answer = url.includes("/detector-evidence")
      ? (routes.evidence ?? { status: 200, body: NO_EVIDENCE })
      : url.includes("/repeats")
        ? (routes.repeats ?? { status: 200, body: REPEATS })
        : method === "POST"
          ? (routes.post ?? PENDING)
          : routes.getAfterPost && postedAny
            ? routes.getAfterPost
            : // As the server: once a POST was accepted, the review is pending.
              posted
              ? PENDING
              : routes.get;
    if (method === "POST") postedAny = true;
    if (method === "POST" && answer !== "never" && answer.status === 202) posted = true;
    if (answer === "never") return new Promise<Response>(() => {});
    return new Response(answer.body === undefined ? null : JSON.stringify(answer.body), {
      status: answer.status,
    });
  });
  vi.stubGlobal("fetch", fetchMock);
  return calls;
}

function renderPanel(onClose = vi.fn()) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <AiReviewPanel recordId="ep-1" onClose={onClose} />
    </QueryClientProvider>,
  );
  return onClose;
}

function reviewed(verdict: string) {
  return {
    status: 200,
    body: {
      label: LABEL,
      episode_id: "ep-1",
      status: "reviewed",
      verdict,
      reason: "The air temperature rose while the vents stayed shut.",
      confidence: "medium",
      model: "claude-x",
      prompt_version: "ai-review-2026-12-16.1",
    },
  };
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("AiReviewPanel", () => {
  it("uses the shared side panel with its test ids and title", async () => {
    stub({ get: reviewed("cannot_tell") });
    const onClose = renderPanel();
    expect(screen.getByRole("dialog", { name: "AI review" })).toBeTruthy();
    expect(screen.getByTestId("ai-review-panel")).toBeTruthy();
    fireEvent.click(screen.getByTestId("ai-review-close"));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("shows the label while loading", () => {
    stub({ get: "never", repeats: "never" });
    renderPanel();
    expect(screen.getByTestId("ai-review-loading")).toBeTruthy();
    expect(screen.getByTestId("ai-review-label").textContent).toBe(LABEL);
  });

  it.each([
    ["plausible_fault", "Plausible fault"],
    ["likely_false_alarm", "Likely false alarm"],
    ["cannot_tell", "Cannot tell"],
  ])("maps the verdict %s to '%s' with reason, confidence and provenance", async (verdict, words) => {
    stub({ get: reviewed(verdict) });
    renderPanel();
    expect((await screen.findByTestId("ai-review-verdict")).textContent).toBe(words);
    expect(screen.getByTestId("ai-review-label").textContent).toBe(LABEL);
    expect(screen.getByTestId("ai-review-reason").textContent).toContain("vents stayed shut");
    expect(screen.getByTestId("ai-review-confidence").textContent).toContain("medium");
    expect(screen.getByTestId("ai-review-model").textContent).toBe(
      "Model claude-x · prompt ai-review-2026-12-16.1",
    );
    // A reviewed answer offers no request action.
    expect(screen.queryByTestId("ai-review-request")).toBeNull();
  });

  it("shows 'AI review in progress' and the label while pending", async () => {
    stub({ get: { status: 200, body: { episode_id: "ep-1", status: "pending" } } });
    renderPanel();
    expect((await screen.findByTestId("ai-review-pending")).textContent).toBe(
      "AI review in progress",
    );
    expect(screen.getByTestId("ai-review-label").textContent).toBe(LABEL);
    expect(screen.queryByTestId("ai-review-verdict")).toBeNull();
  });

  it("treats a 404 as the empty state with the label and the request action", async () => {
    stub({ get: { status: 404, body: { detail: "No AI review" } } });
    renderPanel();
    expect((await screen.findByTestId("ai-review-empty")).textContent).toBe("No AI review yet.");
    expect(screen.getByTestId("ai-review-label").textContent).toBe(LABEL);
    expect(screen.getByTestId("ai-review-request")).toBeTruthy();
    expect(screen.queryByTestId("ai-review-error")).toBeNull();
  });

  it("shows the label in the error state", async () => {
    stub({ get: { status: 500, body: { detail: "boom" } } });
    renderPanel();
    expect(await screen.findByTestId("ai-review-error")).toBeTruthy();
    expect(screen.getByTestId("ai-review-label").textContent).toBe(LABEL);
  });

  it.each([
    ["unknown", "ai-review-unknown"],
    ["failed", "ai-review-failed"],
  ])("a %s review shows a plain sentence and allows a new request", async (status, testId) => {
    stub({ get: { status: 200, body: { episode_id: "ep-1", status } } });
    renderPanel();
    expect(await screen.findByTestId(testId)).toBeTruthy();
    expect(screen.getByTestId("ai-review-request")).toBeTruthy();
  });

  it("needs two clicks to request: the first sends no POST", async () => {
    const calls = stub({ get: { status: 404 } });
    renderPanel();
    fireEvent.click(await screen.findByTestId("ai-review-request-trigger"));
    const posts = () => calls.filter((c) => c.method === "POST");
    expect(posts()).toHaveLength(0);
    fireEvent.click(screen.getByTestId("ai-review-request-confirm"));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]?.url).toContain("/api/bff/feedback/episodes/ep-1/ai-review?");
    expect(posts()[0]?.url).toContain("tenant_id=tenant_1");
    expect(await screen.findByTestId("ai-review-pending")).toBeTruthy();
  });

  it("a 409 ai_review_disabled shows the switched-off notice and hides the action", async () => {
    stub({ get: { status: 404 }, post: { status: 409, body: { detail: "ai_review_disabled" } } });
    renderPanel();
    fireEvent.click(await screen.findByTestId("ai-review-request-trigger"));
    fireEvent.click(screen.getByTestId("ai-review-request-confirm"));
    expect((await screen.findByTestId("ai-review-disabled")).textContent).toBe(
      "AI review is switched off.",
    );
    expect(screen.queryByTestId("ai-review-request")).toBeNull();
    expect(screen.queryByTestId("ai-review-request-trigger")).toBeNull();
    expect(screen.getByTestId("ai-review-label").textContent).toBe(LABEL);
  });

  it("a 409 not_reviewable keeps the action and says why", async () => {
    stub({ get: { status: 404 }, post: { status: 409, body: { detail: "not_reviewable" } } });
    renderPanel();
    fireEvent.click(await screen.findByTestId("ai-review-request-trigger"));
    fireEvent.click(screen.getByTestId("ai-review-request-confirm"));
    expect((await screen.findByTestId("ai-review-request-error")).textContent).toContain(
      "cannot be reviewed",
    );
    expect(screen.queryByTestId("ai-review-disabled")).toBeNull();
    expect(screen.getByTestId("ai-review-request-trigger")).toBeTruthy();
  });

  it("a 503 publish_failed says the review could not be started and keeps the action", async () => {
    const calls = stub({
      get: { status: 404 },
      post: { status: 503, body: { detail: "publish_failed" } },
      getAfterPost: {
        status: 200,
        body: { episode_id: "ep-1", status: "failed", error: "publish_failed" },
      },
    });
    renderPanel();
    fireEvent.click(await screen.findByTestId("ai-review-request-trigger"));
    fireEvent.click(screen.getByTestId("ai-review-request-confirm"));
    const postIndex = () => calls.findIndex((c) => c.method === "POST");
    const reviewGetAfterPost = () =>
      calls.slice(postIndex() + 1).some((c) => c.method === "GET" && c.url.includes("/ai-review?"));
    // Wait for the refetch after the POST to land: the failed row replaces the empty state.
    await waitFor(() => {
      expect(postIndex()).toBeGreaterThanOrEqual(0);
      expect(reviewGetAfterPost()).toBe(true);
      expect(screen.getByTestId("ai-review-failed")).toBeTruthy();
    });
    expect(screen.getByTestId("ai-review-request-error").textContent).toBe(
      "The AI review could not be started. Try again in a minute.",
    );
    expect(screen.getByTestId("ai-review-request-trigger")).toBeTruthy();
  });

  it("a 500 without detail keeps the generic request error", async () => {
    stub({ get: { status: 404 }, post: { status: 500 } });
    renderPanel();
    fireEvent.click(await screen.findByTestId("ai-review-request-trigger"));
    fireEvent.click(screen.getByTestId("ai-review-request-confirm"));
    expect((await screen.findByTestId("ai-review-request-error")).textContent).toBe(
      "Could not request the AI review. Try again.",
    );
  });

  it("an unrecognised status says the status is not known, with no verdict or action", async () => {
    stub({ get: { status: 200, body: { episode_id: "ep-1", status: "queued_later" } } });
    renderPanel();
    expect((await screen.findByTestId("ai-review-status-unknown")).textContent).toBe(
      "AI review status is not known.",
    );
    expect(screen.getByTestId("ai-review-label").textContent).toBe(LABEL);
    expect(screen.queryByTestId("ai-review-error")).toBeNull();
    expect(screen.queryByTestId("ai-review-verdict")).toBeNull();
    expect(screen.queryByTestId("ai-review-request")).toBeNull();
  });

  it("a missing status also says the status is not known", async () => {
    stub({ get: { status: 200, body: { episode_id: "ep-1" } } });
    renderPanel();
    expect((await screen.findByTestId("ai-review-status-unknown")).textContent).toBe(
      "AI review status is not known.",
    );
    expect(screen.queryByTestId("ai-review-result")).toBeNull();
  });

  it("shows the detector evidence under the repeat facts", async () => {
    const calls = stub({
      get: reviewed("cannot_tell"),
      evidence: {
        status: 200,
        body: {
          episode_id: "ep-1",
          available: true,
          detector_id: "zz_made_up_check",
          channels: ["probe_a"],
          pair: null,
          facts: { zz_level: 1.23456 },
          sample_count: 12,
        },
      },
    });
    renderPanel();
    const facts = await screen.findByTestId("detector-evidence-facts");
    expect(facts.textContent).toContain("Zz level1.235");
    expect(facts.textContent).toContain("Samples12");
    expect(
      calls.some((c) =>
        c.url.startsWith("/api/bff/anomalies/episodes/ep-1/detector-evidence?tenant_id=tenant_1"),
      ),
    ).toBe(true);
    const repeats = await screen.findByTestId("repeat-facts");
    const evidence = screen.getByTestId("detector-evidence");
    expect(
      repeats.compareDocumentPosition(evidence) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    // The fixed AI label stays the first line of the panel body.
    const label = screen.getByTestId("ai-review-label");
    expect(label.compareDocumentPosition(evidence) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(label.compareDocumentPosition(repeats) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("shows the repeat facts", async () => {
    stub({ get: reviewed("cannot_tell") });
    renderPanel();
    expect((await screen.findByTestId("repeat-facts-count")).textContent).toContain(
      "2 other times",
    );
  });
});

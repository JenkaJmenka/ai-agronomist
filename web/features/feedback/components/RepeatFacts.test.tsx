import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { NO_LEVEL_REASONS } from "@/features/feedback/api/ai-review";
import { RepeatFacts } from "@/features/feedback/components/RepeatFacts";

vi.mock("@/lib/useScope", () => ({ useScope: () => ({ tenant: "tenant_1", gh: "gh_1" }) }));

const BASE = {
  episode_id: "ep-1",
  detector_id: "stuck_tolerant",
  channel: "air_temperature",
  window_days: 180,
  window_start: "2026-06-04T08:00:00Z",
  window_end: "2027-05-30T08:00:00Z",
  source: "site_detector_episodes",
  includes_shadow: false,
  same_detector: {
    count: 5,
    earlier_count: 3,
    first_onset: "2026-07-01T10:00:00Z",
    last_onset: "2027-01-20T10:00:00Z",
  },
  same_level: null,
  level_rule: null,
  no_level_reason: null,
  others_without_level: null,
};

let fetchMock: ReturnType<typeof vi.fn>;

function respond(status: number, body?: unknown) {
  fetchMock = vi.fn(
    async () => new Response(body === undefined ? null : JSON.stringify(body), { status }),
  );
  vi.stubGlobal("fetch", fetchMock);
}

function renderFacts() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <RepeatFacts recordId="ep-1" />
    </QueryClientProvider>,
  );
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("RepeatFacts", () => {
  it("says the count, the window and the earlier count in plain words", async () => {
    respond(200, BASE);
    renderFacts();
    expect((await screen.findByTestId("repeat-facts-count")).textContent).toBe(
      "This detector fired 5 other times on this sensor between 2026-06-04 and 2027-05-30 (3 before this one).",
    );
    expect(screen.getByTestId("repeat-facts-dates").textContent).toBe(
      "The first was on 2026-07-01. The last was on 2027-01-20.",
    );
    expect(screen.queryByTestId("repeat-facts-shadow")).toBeNull();
    expect(screen.queryByTestId("repeat-facts-same-level")).toBeNull();
    const url = String(fetchMock.mock.calls[0]?.[0]);
    expect(url).toContain("/api/bff/anomalies/episodes/ep-1/repeats?");
    expect(url).toContain("greenhouse_id=gh_1");
  });

  it("says how many were at the same level and how many had no level", async () => {
    respond(200, {
      ...BASE,
      same_level: { count: 2, earlier_count: 1 },
      level_rule: "frozen_level_within_dwell_width",
      others_without_level: 1,
    });
    renderFacts();
    expect((await screen.findByTestId("repeat-facts-same-level")).textContent).toBe(
      "2 of them at the same level.",
    );
    expect(screen.getByTestId("repeat-facts-without-level").textContent).toBe(
      "1 of them have no level.",
    );
    expect(screen.queryByTestId("repeat-facts-no-level")).toBeNull();
  });

  // Literal copies of the sentences in RepeatFacts.tsx: a changed word there must fail here.
  const NO_LEVEL_TEXT: Record<string, string> = {
    detector_gives_no_level: "This detector gives no level.",
    level_missing: "This episode has no recorded level, so levels cannot be compared.",
    width_missing: "The level width is not known, so levels cannot be compared.",
    too_many_episodes: "There are too many episodes to compare levels.",
  };

  it("has a literal sentence for every no_level_reason", () => {
    expect(Object.keys(NO_LEVEL_TEXT).sort()).toEqual([...NO_LEVEL_REASONS].sort());
  });

  it.each(
    Object.entries(NO_LEVEL_TEXT),
  )("renders the sentence for no_level_reason %s", async (reason, sentence) => {
    respond(200, { ...BASE, no_level_reason: reason });
    renderFacts();
    const line = await screen.findByTestId("repeat-facts-no-level");
    expect(line.textContent).toBe(sentence);
  });

  it("says 'This detector gives no level.' for detector_gives_no_level", async () => {
    respond(200, { ...BASE, no_level_reason: "detector_gives_no_level" });
    renderFacts();
    expect((await screen.findByTestId("repeat-facts-no-level")).textContent).toBe(
      "This detector gives no level.",
    );
  });

  it("notes shadow episodes and omits dates when there are none", async () => {
    respond(200, {
      ...BASE,
      includes_shadow: true,
      same_detector: { count: 1, earlier_count: 0, first_onset: null, last_onset: null },
    });
    renderFacts();
    expect((await screen.findByTestId("repeat-facts-shadow")).textContent).toBe(
      "Shadow episodes included.",
    );
    expect(screen.getByTestId("repeat-facts-count").textContent).toContain("fired 1 other time ");
    expect(screen.queryByTestId("repeat-facts-dates")).toBeNull();
  });

  it("shows the empty state on 404", async () => {
    respond(404, { detail: "Episode not found" });
    renderFacts();
    expect((await screen.findByTestId("repeat-facts-empty")).textContent).toBe(
      "No repeat facts for this episode.",
    );
    expect(screen.getByTestId("repeat-facts")).toBeTruthy();
  });

  it("shows the error state on a server error", async () => {
    respond(500, { detail: "boom" });
    renderFacts();
    expect(await screen.findByTestId("repeat-facts-error")).toBeTruthy();
    expect(screen.queryByTestId("repeat-facts-count")).toBeNull();
  });

  it("shows the loading state first", () => {
    fetchMock = vi.fn(() => new Promise<Response>(() => {}));
    vi.stubGlobal("fetch", fetchMock);
    renderFacts();
    expect(screen.getByTestId("repeat-facts-loading")).toBeTruthy();
  });
});

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { DriftWatchEpisode } from "@/features/drift-watch/api/driftWatch";
import { DriftFeedbackButtons } from "@/features/drift-watch/components/DriftFeedbackButtons";

vi.mock("@/lib/useScope", () => ({
  useScope: vi.fn(() => ({ tenant: "tenant_1", gh: "gh_A" })),
}));

const episode = (label: string | null): DriftWatchEpisode =>
  ({
    input_id: "in1",
    direction: "+",
    first_detected_ts: "2026-10-01T00:00:00+00:00",
    label,
  }) as DriftWatchEpisode;

function renderButtons(label: string | null) {
  const client = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
  const invalidate = vi.spyOn(client, "invalidateQueries");
  render(
    <QueryClientProvider client={client}>
      <DriftFeedbackButtons episode={episode(label)} />
    </QueryClientProvider>,
  );
  return invalidate;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("DriftFeedbackButtons clear label", () => {
  it("hides the control when the episode has no label", () => {
    renderButtons(null);
    expect(screen.queryByTestId("feedback-clear")).toBeNull();
  });

  it("sends DELETE with encoded params and invalidates drift-watch", async () => {
    const fetchMock = vi.fn(async () => new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchMock);
    const invalidate = renderButtons("false_alarm");
    fireEvent.click(screen.getByTestId("feedback-clear"));
    await waitFor(() => expect(invalidate).toHaveBeenCalledWith({ queryKey: ["drift-watch"] }));
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(init.method).toBe("DELETE");
    expect(url).toContain("direction=%2B");
    expect(url).toContain("first_detected_ts=2026-10-01T00%3A00%3A00%2B00%3A00");
    expect(url).toContain("tenant_id=tenant_1");
  });

  it("treats 404 as already cleared", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response("nope", { status: 404 })),
    );
    const invalidate = renderButtons("confirmed_drift");
    fireEvent.click(screen.getByTestId("feedback-clear"));
    await waitFor(() => expect(invalidate).toHaveBeenCalled());
    expect(screen.queryByTestId("feedback-clear-error")).toBeNull();
  });
});

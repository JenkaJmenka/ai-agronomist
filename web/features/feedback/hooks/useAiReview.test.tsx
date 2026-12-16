import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  AI_REVIEW_POLL_MS,
  aiReviewRefetchInterval,
  useAiReview,
} from "@/features/feedback/hooks/useAiReview";

vi.mock("@/lib/useScope", () => ({ useScope: () => ({ tenant: "tenant_1", gh: "gh_1" }) }));

let fetchMock: ReturnType<typeof vi.fn>;

function respond(status: number, body?: unknown) {
  fetchMock = vi.fn(
    async () => new Response(body === undefined ? null : JSON.stringify(body), { status }),
  );
  vi.stubGlobal("fetch", fetchMock);
}

function wrapper({ children }: { readonly children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("aiReviewRefetchInterval", () => {
  it("polls only while pending", () => {
    expect(aiReviewRefetchInterval({ episode_id: "e", status: "pending" })).toBe(AI_REVIEW_POLL_MS);
    expect(AI_REVIEW_POLL_MS).toBe(3_000);
    for (const status of ["reviewed", "unknown", "failed"] as const) {
      expect(aiReviewRefetchInterval({ episode_id: "e", status })).toBe(false);
    }
    expect(aiReviewRefetchInterval(null)).toBe(false);
    expect(aiReviewRefetchInterval(undefined)).toBe(false);
  });
});

describe("useAiReview", () => {
  it("resolves a 404 to null data, not an error", async () => {
    respond(404, { detail: "no review" });
    const { result } = renderHook(() => useAiReview("ep-1"), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data).toBeNull();
    expect(result.current.isError).toBe(false);
  });

  it("polls again after about 3 s while pending", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    respond(200, { episode_id: "ep-1", status: "pending" });
    renderHook(() => useAiReview("ep-1"), { wrapper });
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3_500);
    });
    expect(fetchMock.mock.calls.length).toBeGreaterThanOrEqual(2);
  });

  it("does not poll once reviewed", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    respond(200, { episode_id: "ep-1", status: "reviewed", verdict: "cannot_tell" });
    renderHook(() => useAiReview("ep-1"), { wrapper });
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(15_000);
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});

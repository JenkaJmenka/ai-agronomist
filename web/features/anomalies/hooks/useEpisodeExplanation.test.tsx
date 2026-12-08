import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useEpisodeExplanation } from "@/features/anomalies/hooks/useEpisodeExplanation";

const scope = { tenant: "tenant_7", gh: "gh_A" };
vi.mock("@/lib/useScope", () => ({ useScope: () => scope }));

let fetchMock: ReturnType<typeof vi.fn>;

function respond(status: string) {
  fetchMock = vi.fn(
    async () => new Response(JSON.stringify({ episode_id: "e1", status }), { status: 200 }),
  );
  vi.stubGlobal("fetch", fetchMock);
}

function wrapperFor(client: QueryClient) {
  return function Wrapper({ children }: { readonly children: ReactNode }) {
    return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  };
}

beforeEach(() => {
  scope.gh = "gh_A";
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("useEpisodeExplanation", () => {
  it("refetches with the new greenhouse when the scope changes", async () => {
    respond("explained");
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { rerender } = renderHook(() => useEpisodeExplanation("rec-1"), {
      wrapper: wrapperFor(client),
    });
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    scope.gh = "gh_B";
    rerender();
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    const url = new URL(String(fetchMock.mock.calls[1]?.[0]), "http://localhost");
    expect(url.searchParams.get("greenhouse_id")).toBe("gh_B");
  });

  it("polls again after 10 s while pending", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    respond("pending");
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    renderHook(() => useEpisodeExplanation("rec-1"), { wrapper: wrapperFor(client) });
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_500);
    });
    expect(fetchMock.mock.calls.length).toBeGreaterThanOrEqual(2);
  });

  it("does not poll once explained", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    respond("explained");
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    renderHook(() => useEpisodeExplanation("rec-1"), { wrapper: wrapperFor(client) });
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});

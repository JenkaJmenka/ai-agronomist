import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { NuqsTestingAdapter } from "nuqs/adapters/testing";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { useDriftChartSeries } from "@/features/drift-watch/hooks/useDriftChartSeries";

const WEEK = 7 * 86_400_000;
const ANCHOR_MS = Date.parse("2026-11-30T23:00:00Z");
const iso = (ms: number) => new Date(ms).toISOString();

function payload(windowStart: string, windowEnd: string) {
  return {
    input_id: "in_1",
    kind: "paired_probes",
    target_channel: "chan_x",
    unit: "u",
    status: "armed",
    alert_state: "enabled",
    min_shift: 0.3,
    alert_floor: 0.5,
    h: 4,
    window_start: windowStart,
    window_end: windowEnd,
    points: [],
    episodes: [],
    replay_mismatch: 0,
    reason: null,
  };
}

/**
 * Answers the default request with the last 13 weeks at once, and holds each range request (its
 * own start/end) until `release` is called.
 */
function stubSeriesFetch() {
  const held: Array<() => void> = [];
  const fetchMock = vi.fn((url: string, _init?: RequestInit) => {
    const parsed = new URL(String(url), "http://x");
    const start = parsed.searchParams.get("start");
    const end = parsed.searchParams.get("end");
    const body =
      start && end ? payload(start, end) : payload(iso(ANCHOR_MS - 13 * WEEK), iso(ANCHOR_MS));
    const answer = { ok: true, status: 200, json: () => Promise.resolve(body) };
    if (!(start && end)) return Promise.resolve(answer);
    return new Promise((resolve) => {
      held.push(() => resolve(answer));
    });
  });
  vi.stubGlobal("fetch", fetchMock);
  const release = () => {
    for (const go of held.splice(0)) go();
  };
  return { fetchMock, release, heldCount: () => held.length };
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("useDriftChartSeries", () => {
  it("returns the same year bounds object on every render while the visit is unchanged", async () => {
    const { release, heldCount } = stubSeriesFetch();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const wrapper = ({ children }: { children: ReactNode }) => (
      <NuqsTestingAdapter searchParams="" hasMemory>
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      </NuqsTestingAdapter>
    );
    const { result, rerender } = renderHook(
      () => useDriftChartSeries("tenant_1", "gh_A", "in_1", true, null),
      { wrapper },
    );
    await waitFor(() => expect(result.current.yearBounds).not.toBeNull());
    const first = result.current.yearBounds;
    expect(first).toEqual({ fromMs: ANCHOR_MS - 52 * WEEK, toMs: ANCHOR_MS });
    // The year has not arrived yet: the same object across a rerender with the same arguments.
    expect(result.current.year.data).toBeUndefined();
    rerender();
    expect(result.current.yearBounds).toBe(first);

    await waitFor(() => expect(heldCount()).toBe(1));
    act(release);
    await waitFor(() => expect(result.current.year.data).toBeDefined());
    expect(result.current.yearBounds).toBe(first);
    rerender();
    expect(result.current.yearBounds).toBe(first);
  });
});

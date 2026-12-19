import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { NuqsTestingAdapter, type UrlUpdateEvent } from "nuqs/adapters/testing";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  useOverviewPin,
  useStaleOverviewPinCleanup,
} from "@/features/anomalies/hooks/useOverviewPin";
import { useDateRange } from "@/lib/useDateRange";

afterEach(cleanup);

const PERIOD_START = "2026-12-01T00:00:00+00:00";
const PERIOD_END = "2026-12-05T23:00:00+00:00";
const FIVE_DAYS = "?from=2026-12-01T00:00:00.000Z&to=2026-12-06T00:00:00.000Z";
const PINNED_DAY = `?from=2026-12-03T00:00:00.000Z&to=2026-12-04T00:00:00.000Z&overviewFrom=${encodeURIComponent(
  PERIOD_START,
)}&overviewTo=${encodeURIComponent(PERIOD_END)}`;

function setup(searchParams: string) {
  const onUrlUpdate = vi.fn<(event: UrlUpdateEvent) => void>();
  function wrapper({ children }: { readonly children: ReactNode }) {
    return (
      <NuqsTestingAdapter searchParams={searchParams} onUrlUpdate={onUrlUpdate} hasMemory>
        {children}
      </NuqsTestingAdapter>
    );
  }
  const hook = renderHook(() => useOverviewPin(), { wrapper });
  return { ...hook, onUrlUpdate };
}

function lastParams(onUrlUpdate: ReturnType<typeof setup>["onUrlUpdate"]): URLSearchParams {
  const event = onUrlUpdate.mock.calls.at(-1)?.[0];
  if (event === undefined) throw new Error("no URL update");
  return event.searchParams;
}

describe("useOverviewPin", () => {
  it("has no pin and writes nothing for a plain period", async () => {
    const { result, onUrlUpdate } = setup(FIVE_DAYS);
    expect(result.current.pin).toBeNull();
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(onUrlUpdate).not.toHaveBeenCalled();
  });

  it("showDay writes from, to, overviewFrom and overviewTo in one URL update", async () => {
    const { result, onUrlUpdate } = setup(FIVE_DAYS);
    act(() => result.current.showDay("2026-12-03", PERIOD_START, PERIOD_END));

    await waitFor(() => expect(onUrlUpdate).toHaveBeenCalledTimes(1));
    const params = lastParams(onUrlUpdate);
    expect(params.get("from")).toBe("2026-12-03T00:00:00.000Z");
    expect(params.get("to")).toBe("2026-12-04T00:00:00.000Z");
    expect(params.get("overviewFrom")).toBe(PERIOD_START);
    expect(params.get("overviewTo")).toBe(PERIOD_END);
    await waitFor(() =>
      expect(result.current.pin).toEqual({
        windowStart: PERIOD_START,
        windowEnd: PERIOD_END,
        day: "2026-12-03",
      }),
    );
    // The pin is active, so nothing removes the params afterwards.
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(onUrlUpdate).toHaveBeenCalledTimes(1);
  });

  it("a second showDay keeps the pinned strings", async () => {
    const { result, onUrlUpdate } = setup(FIVE_DAYS);
    act(() => result.current.showDay("2026-12-03", PERIOD_START, PERIOD_END));
    await waitFor(() => expect(onUrlUpdate).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(result.current.pin?.day).toBe("2026-12-03"));

    act(() =>
      result.current.showDay(
        "2026-12-04",
        "2026-12-03T00:00:00+00:00",
        "2026-12-03T23:00:00+00:00",
      ),
    );
    await waitFor(() => expect(onUrlUpdate).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(result.current.pin?.day).toBe("2026-12-04"));
    const params = lastParams(onUrlUpdate);
    expect(params.get("from")).toBe("2026-12-04T00:00:00.000Z");
    expect(params.get("to")).toBe("2026-12-05T00:00:00.000Z");
    expect(params.get("overviewFrom")).toBe(PERIOD_START);
    expect(params.get("overviewTo")).toBe(PERIOD_END);
  });

  it("removes stale overview params when from/to becomes a two-day range", async () => {
    // Another control (the period picker) writes from/to; the pin hook reacts.
    const onUrlUpdate = vi.fn<(event: UrlUpdateEvent) => void>();
    function wrapper({ children }: { readonly children: ReactNode }) {
      return (
        <NuqsTestingAdapter searchParams={PINNED_DAY} onUrlUpdate={onUrlUpdate} hasMemory>
          {children}
        </NuqsTestingAdapter>
      );
    }
    const { result } = renderHook(() => ({ pin: useOverviewPin(), range: useDateRange() }), {
      wrapper,
    });
    expect(result.current.pin.pin?.day).toBe("2026-12-03");

    act(() => {
      void result.current.range[1]({
        from: new Date("2026-12-03T00:00:00.000Z"),
        to: new Date("2026-12-05T00:00:00.000Z"),
      });
    });
    await waitFor(() => expect(lastParams(onUrlUpdate).has("overviewFrom")).toBe(false));
    const params = lastParams(onUrlUpdate);
    expect(params.has("overviewTo")).toBe(false);
    expect(params.get("from")).toBe("2026-12-03T00:00:00.000Z");
    expect(params.get("to")).toBe("2026-12-05T00:00:00.000Z");
    expect(onUrlUpdate.mock.calls.at(-1)?.[0].options.history).toBe("replace");
    expect(result.current.pin.pin).toBeNull();
  });

  it("showPeriod writes the period and removes both overview params", async () => {
    const { result, onUrlUpdate } = setup(PINNED_DAY);
    expect(result.current.pin?.day).toBe("2026-12-03");

    act(() => result.current.showPeriod());
    await waitFor(() => expect(onUrlUpdate).toHaveBeenCalledTimes(1));
    const params = lastParams(onUrlUpdate);
    expect(params.get("from")).toBe("2026-12-01T00:00:00.000Z");
    expect(params.get("to")).toBe("2026-12-05T23:00:00.000Z");
    expect(params.has("overviewFrom")).toBe(false);
    expect(params.has("overviewTo")).toBe(false);
    await waitFor(() => expect(result.current.pin).toBeNull());
  });
});

describe("useStaleOverviewPinCleanup", () => {
  function renderCleanup(searchParams: string) {
    const onUrlUpdate = vi.fn<(event: UrlUpdateEvent) => void>();
    // No `hasMemory`: its mount-time re-render resets the nuqs queue and would
    // drop a write made in the first effect, as this hook's is.
    function wrapper({ children }: { readonly children: ReactNode }) {
      return (
        <NuqsTestingAdapter searchParams={searchParams} onUrlUpdate={onUrlUpdate}>
          {children}
        </NuqsTestingAdapter>
      );
    }
    renderHook(() => useStaleOverviewPinCleanup(), { wrapper });
    return onUrlUpdate;
  }

  it("removes both stale overview params in one history replace", async () => {
    const onUrlUpdate = renderCleanup(
      `?from=2026-12-02T00:00:00.000Z&to=2026-12-04T00:00:00.000Z&overviewFrom=${encodeURIComponent(
        PERIOD_START,
      )}&overviewTo=${encodeURIComponent(PERIOD_END)}`,
    );
    await waitFor(() => expect(onUrlUpdate).toHaveBeenCalledTimes(1));
    const params = lastParams(onUrlUpdate);
    expect(params.has("overviewFrom")).toBe(false);
    expect(params.has("overviewTo")).toBe(false);
    expect(params.get("from")).toBe("2026-12-02T00:00:00.000Z");
    expect(params.get("to")).toBe("2026-12-04T00:00:00.000Z");
    expect(onUrlUpdate.mock.calls.at(-1)?.[0].options.history).toBe("replace");
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(onUrlUpdate).toHaveBeenCalledTimes(1);
  });

  it("writes nothing while the pin is active", async () => {
    const onUrlUpdate = renderCleanup(PINNED_DAY);
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(onUrlUpdate).not.toHaveBeenCalled();
  });
});

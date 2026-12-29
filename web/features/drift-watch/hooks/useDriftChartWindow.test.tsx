import { act, renderHook, waitFor } from "@testing-library/react";
import { NuqsTestingAdapter, type UrlUpdateEvent } from "nuqs/adapters/testing";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useDriftChartWindow } from "@/features/drift-watch/hooks/useDriftChartWindow";
import { type ChartWindow, DAY_MS } from "@/features/drift-watch/lib/driftChartWindow";

/**
 * nuqs merges writes queued in the same tick into one URL update, so two `setState` calls would
 * still reach `onUrlUpdate` once. The real hook runs; its setter is wrapped to count the writes.
 */
const setterCalls = vi.hoisted(() => vi.fn<(values: unknown) => void>());

vi.mock("nuqs", async (importOriginal) => {
  const actual = await importOriginal<typeof import("nuqs")>();
  const useQueryStates = ((...args: Parameters<typeof actual.useQueryStates>) => {
    const [state, setState] = actual.useQueryStates(...args);
    const counted: typeof setState = (values, options) => {
      setterCalls(values);
      return setState(values, options);
    };
    return [state, counted] as const;
  }) as typeof actual.useQueryStates;
  return { ...actual, useQueryStates };
});

const YEAR_FROM = Date.parse("2025-12-01T00:00:00Z");
const YEAR: ChartWindow = { fromMs: YEAR_FROM, toMs: YEAR_FROM + 364 * DAY_MS };

function renderWindowHook(searchParams: string, focusMs: number | null = null) {
  const onUrlUpdate = vi.fn<(event: UrlUpdateEvent) => void>();
  const wrapper = ({ children }: { children: ReactNode }) => (
    <NuqsTestingAdapter searchParams={searchParams} onUrlUpdate={onUrlUpdate} hasMemory>
      {children}
    </NuqsTestingAdapter>
  );
  const view = renderHook(() => useDriftChartWindow(YEAR, focusMs), { wrapper });
  return { ...view, onUrlUpdate };
}

/** Let any queued nuqs URL flush run, so "no update" is a real observation. */
async function settle(): Promise<void> {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 100));
  });
}

describe("useDriftChartWindow", () => {
  beforeEach(() => setterCalls.mockClear());

  it("reads the default window when the URL has none", async () => {
    const { result, onUrlUpdate } = renderWindowHook("");
    // The last 13 weeks of the year.
    expect(result.current.window).toEqual({ fromMs: YEAR.toMs - 91 * DAY_MS, toMs: YEAR.toMs });
    await settle();
    expect(onUrlUpdate).not.toHaveBeenCalled();
    expect(setterCalls).not.toHaveBeenCalled();
  });

  it("reads a window from chartFrom and chartTo", () => {
    const { result } = renderWindowHook(
      "?chartFrom=2026-02-01T00:00:00Z&chartTo=2026-03-01T06:00:00Z",
    );
    expect(result.current.window).toEqual({
      fromMs: Date.parse("2026-02-01T00:00:00Z"),
      toMs: Date.parse("2026-03-01T06:00:00Z"),
    });
  });

  it("ignores an unparseable window", async () => {
    const { result, onUrlUpdate } = renderWindowHook(
      "?chartFrom=not-a-date&chartTo=2026-03-01T00:00:00Z",
    );
    expect(result.current.window).toEqual({ fromMs: YEAR.toMs - 91 * DAY_MS, toMs: YEAR.toMs });
    await settle();
    expect(onUrlUpdate).not.toHaveBeenCalled();
  });

  it("writes both keys in one URL update and removes them on reset", async () => {
    const { result, onUrlUpdate } = renderWindowHook("?tenant=t1");
    // Not on whole hours: the hook rounds to the nearest hour.
    const win: ChartWindow = {
      fromMs: Date.parse("2026-02-01T10:20:00Z"),
      toMs: Date.parse("2026-03-01T06:40:00Z"),
    };

    act(() => result.current.setWindow(win));
    await waitFor(() => expect(onUrlUpdate).toHaveBeenCalledTimes(1));
    await settle();
    expect(onUrlUpdate).toHaveBeenCalledTimes(1);
    expect(setterCalls).toHaveBeenCalledTimes(1);
    const written = onUrlUpdate.mock.calls[0]?.[0].searchParams;
    expect(written?.get("chartFrom")).toBe("2026-02-01T10:00:00Z");
    expect(written?.get("chartTo")).toBe("2026-03-01T07:00:00Z");
    expect(written?.get("tenant")).toBe("t1");
    expect(result.current.window).toEqual({
      fromMs: Date.parse("2026-02-01T10:00:00Z"),
      toMs: Date.parse("2026-03-01T07:00:00Z"),
    });

    act(() => result.current.reset());
    await waitFor(() => expect(onUrlUpdate).toHaveBeenCalledTimes(2));
    await settle();
    expect(onUrlUpdate).toHaveBeenCalledTimes(2);
    expect(setterCalls).toHaveBeenCalledTimes(2);
    const cleared = onUrlUpdate.mock.calls[1]?.[0].searchParams;
    expect(cleared?.has("chartFrom")).toBe(false);
    expect(cleared?.has("chartTo")).toBe(false);
    expect(cleared?.get("tenant")).toBe("t1");
  });
});

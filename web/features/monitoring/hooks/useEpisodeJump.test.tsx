import { act, renderHook } from "@testing-library/react";
import { NuqsTestingAdapter, type UrlUpdateEvent } from "nuqs/adapters/testing";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { useEpisodeJump } from "@/features/monitoring/hooks/useEpisodeJump";

const URL =
  "?from=2026-06-01T00:00:00.000Z&to=2026-06-03T00:00:00.000Z&channel=probe_a%2Cprobe_b" +
  "&episodeId=rec-1&episodeFrom=2026-06-02T00:00:00.000Z&episodeTo=2026-06-02T04:00:00.000Z";

describe("useEpisodeJump", () => {
  it("clear removes the three episode keys and keeps from, to and channel", async () => {
    const onUrlUpdate = vi.fn<(event: UrlUpdateEvent) => void>();
    function wrapper({ children }: { readonly children: ReactNode }) {
      return (
        <NuqsTestingAdapter searchParams={URL} onUrlUpdate={onUrlUpdate} hasMemory>
          {children}
        </NuqsTestingAdapter>
      );
    }
    const { result } = renderHook(() => useEpisodeJump(), { wrapper });

    // Control: the keys are read before clear, so their removal is observable.
    expect(result.current.episodeId).toBe("rec-1");
    expect(result.current.band).toEqual([
      Date.parse("2026-06-02T00:00:00.000Z") / 1000,
      Date.parse("2026-06-02T04:00:00.000Z") / 1000,
    ]);

    await act(async () => {
      result.current.clear();
      await new Promise((resolve) => setTimeout(resolve, 20));
    });

    expect(onUrlUpdate).toHaveBeenCalledTimes(1);
    const params = onUrlUpdate.mock.calls[0][0].searchParams;
    expect(params.has("episodeId")).toBe(false);
    expect(params.has("episodeFrom")).toBe(false);
    expect(params.has("episodeTo")).toBe(false);
    expect(params.get("from")).toBe("2026-06-01T00:00:00.000Z");
    expect(params.get("to")).toBe("2026-06-03T00:00:00.000Z");
    expect(params.get("channel")).toBe("probe_a,probe_b");
    expect(result.current.band).toBeNull();
    expect(result.current.episodeId).toBeNull();
  });
});

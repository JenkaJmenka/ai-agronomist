import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { usePanelTop } from "@/features/anomalies/hooks/usePanelTop";

function addAnchor(bottom: number): { setBottom: (b: number) => void; el: HTMLDivElement } {
  const el = document.createElement("div");
  el.setAttribute("data-explanation-anchor", "");
  let current = bottom;
  el.getBoundingClientRect = () => ({ bottom: current }) as DOMRect;
  document.body.appendChild(el);
  return { el, setBottom: (b) => (current = b) };
}

afterEach(() => {
  document.body.innerHTML = "";
  vi.restoreAllMocks();
});

describe("usePanelTop", () => {
  it("returns 0 without an anchor", () => {
    const { result } = renderHook(() => usePanelTop());
    expect(result.current).toBe(0);
  });

  it("rounds the anchor bottom up", () => {
    addAnchor(180.4);
    const { result } = renderHook(() => usePanelTop());
    expect(result.current).toBe(181);
  });

  it("returns 0 after scrolling past the anchor", () => {
    const anchor = addAnchor(180.4);
    const { result } = renderHook(() => usePanelTop());
    expect(result.current).toBe(181);
    anchor.setBottom(-50);
    act(() => {
      window.dispatchEvent(new Event("scroll"));
    });
    expect(result.current).toBe(0);
  });

  it("removes the scroll listener on unmount", () => {
    const spy = vi.spyOn(window, "removeEventListener");
    const { unmount } = renderHook(() => usePanelTop());
    unmount();
    expect(spy).toHaveBeenCalledWith("scroll", expect.any(Function));
  });
});

import { renderHook } from "@testing-library/react";
import { NuqsTestingAdapter } from "nuqs/adapters/testing";
import type { ReactNode } from "react";
import { describe, expect, it } from "vitest";

import { useOpenExplanation } from "@/features/anomalies/hooks/useOpenExplanation";

function openId(searchParams: string): string | null {
  function wrapper({ children }: { readonly children: ReactNode }) {
    return <NuqsTestingAdapter searchParams={searchParams}>{children}</NuqsTestingAdapter>;
  }
  return renderHook(() => useOpenExplanation(), { wrapper }).result.current[0];
}

describe("useOpenExplanation", () => {
  it("returns null for '..'", () => expect(openId("?explanation=..")).toBeNull());
  it("returns null for '.'", () => expect(openId("?explanation=.")).toBeNull());
  it("returns null for an empty value", () => expect(openId("?explanation=")).toBeNull());
  it("returns null when absent", () => expect(openId("")).toBeNull());
  it("returns null for a path-traversal id", () =>
    expect(openId("?explanation=..%2F..%2Fx")).toBeNull());
  it("returns null for an id with a slash", () => expect(openId("?explanation=a%2Fb")).toBeNull());
  it("returns null for an id with a backslash", () =>
    expect(openId("?explanation=a%5Cb")).toBeNull());
  it("returns a hex id", () =>
    expect(openId("?explanation=3f2a9c0e5b7d4e1f8a6c2b9d0e3f4a5b")).toBe(
      "3f2a9c0e5b7d4e1f8a6c2b9d0e3f4a5b",
    ));
  it("returns a normal id", () => expect(openId("?explanation=rec-1")).toBe("rec-1"));
});

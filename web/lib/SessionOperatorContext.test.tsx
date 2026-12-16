import { renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it } from "vitest";

import { SessionOperatorProvider, useOperatorId } from "@/lib/SessionOperatorContext";

function operatorIdFor(email: string | null | undefined): string {
  const wrapper =
    email === undefined
      ? undefined
      : ({ children }: { readonly children: ReactNode }) => (
          <SessionOperatorProvider email={email}>{children}</SessionOperatorProvider>
        );
  return renderHook(() => useOperatorId(), { wrapper }).result.current;
}

describe("useOperatorId", () => {
  it("returns the session email", () => {
    expect(operatorIdFor("anna@example.com")).toBe("anna@example.com");
  });

  it("falls back to 'operator' without a provider, a null email or a blank one", () => {
    expect(operatorIdFor(undefined)).toBe("operator");
    expect(operatorIdFor(null)).toBe("operator");
    expect(operatorIdFor("   ")).toBe("operator");
  });

  it("never exceeds the API's 255-character cap", () => {
    expect(operatorIdFor(`${"a".repeat(300)}@example.com`)).toHaveLength(255);
  });

  it("cuts by code points, never splitting a surrogate pair", () => {
    const id = operatorIdFor(`${"a".repeat(254)}\u{1F600}tail@example.com`);
    expect(Array.from(id)).toHaveLength(255);
    expect(id.endsWith("\u{1F600}")).toBe(true);
    expect(id).not.toMatch(/[\uD800-\uDBFF]$/);
  });
});

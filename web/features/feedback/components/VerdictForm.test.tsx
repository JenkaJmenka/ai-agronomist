import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { VerdictForm } from "@/features/feedback/components/VerdictForm";
import { SessionOperatorProvider } from "@/lib/SessionOperatorContext";

afterEach(cleanup);

function renderForm(email: string | null) {
  const onSubmit = vi.fn();
  render(
    <SessionOperatorProvider email={email}>
      <VerdictForm itemId="inc-1" kind="incident" onSubmit={onSubmit} isSubmitting={false} />
    </SessionOperatorProvider>,
  );
  return onSubmit;
}

describe("VerdictForm operator id (review PR-328 L7)", () => {
  it("has no typed Operator ID field", () => {
    renderForm("anna@example.com");
    expect(screen.queryByLabelText("Operator ID")).toBeNull();
    expect(screen.queryByDisplayValue("operator_1")).toBeNull();
  });

  it("submits the session email as the operator id", () => {
    const onSubmit = renderForm("anna@example.com");
    fireEvent.click(screen.getByTestId("verdict-submit"));
    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({ itemId: "inc-1", operatorId: "anna@example.com" }),
    );
  });

  it("falls back to 'operator' without a session email", () => {
    const onSubmit = renderForm(null);
    fireEvent.click(screen.getByTestId("verdict-submit"));
    expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ operatorId: "operator" }));
  });
});

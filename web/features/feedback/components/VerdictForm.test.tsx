import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ReviewItemKind } from "@/features/feedback/api/feedback";
import { VerdictForm } from "@/features/feedback/components/VerdictForm";
import { SessionOperatorProvider } from "@/lib/SessionOperatorContext";

afterEach(cleanup);

function renderKind(kind: ReviewItemKind) {
  const onSubmit = vi.fn();
  render(
    <SessionOperatorProvider email={null}>
      <VerdictForm itemId="item-1" kind={kind} onSubmit={onSubmit} isSubmitting={false} />
    </SessionOperatorProvider>,
  );
  return onSubmit;
}

function renderForm(email: string | null) {
  const onSubmit = vi.fn();
  render(
    <SessionOperatorProvider email={email}>
      <VerdictForm itemId="inc-1" kind="incident" onSubmit={onSubmit} isSubmitting={false} />
    </SessionOperatorProvider>,
  );
  return onSubmit;
}

describe("VerdictForm", () => {
  it("offers Unclear only for episodes", () => {
    renderKind("episode");
    expect(screen.getAllByRole("radio")).toHaveLength(3);
    expect(screen.getByRole("radio", { name: "Unclear" })).toBeTruthy();
    cleanup();

    renderKind("incident");
    expect(screen.getAllByRole("radio")).toHaveLength(2);
    expect(screen.queryByRole("radio", { name: "Unclear" })).toBeNull();
    // Control: the incident form still renders both of its own radios by name.
    expect(screen.getByRole("radio", { name: "True anomaly" })).toBeTruthy();
    expect(screen.getByRole("radio", { name: "False positive" })).toBeTruthy();
  });

  it("submits the chosen verdict", () => {
    const onDefault = renderKind("episode");
    fireEvent.click(screen.getByTestId("verdict-submit"));
    expect(onDefault).toHaveBeenCalledTimes(1);
    expect(onDefault.mock.calls[0]?.[0]).toMatchObject({
      kind: "episode",
      itemId: "item-1",
      verdict: "confirmed_anomaly",
    });
    cleanup();

    const onUnclear = renderKind("episode");
    fireEvent.click(screen.getByRole("radio", { name: "Unclear" }));
    fireEvent.click(screen.getByTestId("verdict-submit"));
    expect(onUnclear).toHaveBeenCalledTimes(1);
    expect(onUnclear.mock.calls[0]?.[0]).toMatchObject({
      kind: "episode",
      itemId: "item-1",
      verdict: "unclear",
    });
  });
});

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

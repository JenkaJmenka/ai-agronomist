import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ReviewItemKind } from "@/features/feedback/api/feedback";
import { VerdictForm } from "@/features/feedback/components/VerdictForm";

afterEach(cleanup);

function renderForm(kind: ReviewItemKind) {
  const onSubmit = vi.fn();
  render(<VerdictForm itemId="item-1" kind={kind} onSubmit={onSubmit} isSubmitting={false} />);
  return onSubmit;
}

describe("VerdictForm", () => {
  it("offers Unclear only for episodes", () => {
    renderForm("episode");
    expect(screen.getAllByRole("radio")).toHaveLength(3);
    expect(screen.getByRole("radio", { name: "Unclear" })).toBeTruthy();
    cleanup();

    renderForm("incident");
    expect(screen.getAllByRole("radio")).toHaveLength(2);
    expect(screen.queryByRole("radio", { name: "Unclear" })).toBeNull();
    // Control: the incident form still renders both of its own radios by name.
    expect(screen.getByRole("radio", { name: "True anomaly" })).toBeTruthy();
    expect(screen.getByRole("radio", { name: "False positive" })).toBeTruthy();
  });

  it("submits the chosen verdict", () => {
    const onDefault = renderForm("episode");
    fireEvent.click(screen.getByTestId("verdict-submit"));
    expect(onDefault).toHaveBeenCalledTimes(1);
    expect(onDefault.mock.calls[0]?.[0]).toMatchObject({
      kind: "episode",
      itemId: "item-1",
      verdict: "confirmed_anomaly",
    });
    cleanup();

    const onUnclear = renderForm("episode");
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

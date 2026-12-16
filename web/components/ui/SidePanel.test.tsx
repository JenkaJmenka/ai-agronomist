import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { SidePanel } from "@/components/ui/SidePanel";

afterEach(cleanup);

function panel(onClose = vi.fn()) {
  render(
    <SidePanel title="Weather Wind" titleId="t" testId="p" closeTestId="c" onClose={onClose}>
      <button type="button">inside</button>
    </SidePanel>,
  );
  return onClose;
}

describe("SidePanel", () => {
  it("is a modal dialog titled by its heading", () => {
    panel();
    const dialog = screen.getByRole("dialog", { name: "Weather Wind" });
    expect(dialog.getAttribute("aria-modal")).toBe("true");
  });

  it("is pinned to the right and takes the full viewport height", () => {
    panel();
    const cls = screen.getByTestId("p").className;
    expect(cls).toContain("fixed");
    expect(cls).toContain("inset-0");
    expect(cls).toContain("h-dvh");
    expect(cls).toContain("md:left-auto");
  });

  it("closes from the close button and from Esc", () => {
    const onClose = panel();
    fireEvent.click(screen.getByTestId("c"));
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(2);
  });
});

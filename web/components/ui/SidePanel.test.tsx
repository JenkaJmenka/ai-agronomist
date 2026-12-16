import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { SidePanel } from "@/components/ui/SidePanel";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function setWide(wide: boolean) {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: wide,
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  }));
}

function panel(onClose = vi.fn()) {
  render(
    <SidePanel title="Weather Wind" titleId="t" testId="p" closeTestId="c" onClose={onClose}>
      <button type="button">inside</button>
    </SidePanel>,
  );
  return onClose;
}

describe("SidePanel", () => {
  it("is a modal dialog titled by its heading below md", () => {
    setWide(false);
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

  it("is not modal from md up, because the page beside it stays usable", () => {
    setWide(true);
    panel();
    expect(screen.getByTestId("p").getAttribute("aria-modal")).toBeNull();
  });

  it("moves focus in on open and gives it back on close", () => {
    setWide(false);
    const opener = document.createElement("button");
    document.body.append(opener);
    opener.focus();
    panel();
    expect(document.activeElement).toBe(screen.getByTestId("c"));
    cleanup();
    expect(document.activeElement).toBe(opener);
    opener.remove();
  });

  it("wraps Tab inside the panel when modal, and leaves Tab free when wide", () => {
    setWide(false);
    panel();
    screen.getByText("inside").focus();
    const event = new KeyboardEvent("keydown", { key: "Tab", bubbles: true, cancelable: true });
    document.dispatchEvent(event);
    expect(event.defaultPrevented).toBe(true);
    expect(document.activeElement).toBe(screen.getByTestId("c"));
    cleanup();

    setWide(true);
    panel();
    screen.getByText("inside").focus();
    const free = new KeyboardEvent("keydown", { key: "Tab", bubbles: true, cancelable: true });
    document.dispatchEvent(free);
    expect(free.defaultPrevented).toBe(false);
  });
});

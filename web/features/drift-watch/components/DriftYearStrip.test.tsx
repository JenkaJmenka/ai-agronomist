import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";

import { DriftYearStrip } from "@/features/drift-watch/components/DriftYearStrip";
import { type ChartWindow, DAY_MS } from "@/features/drift-watch/lib/driftChartWindow";

const YEAR_FROM = Date.parse("2025-12-01T00:00:00Z");
const YEAR: ChartWindow = { fromMs: YEAR_FROM, toMs: YEAR_FROM + 364 * DAY_MS };
/** Starts at the middle of the year, a quarter of it wide. */
const MID: ChartWindow = { fromMs: YEAR_FROM + 182 * DAY_MS, toMs: YEAR_FROM + 273 * DAY_MS };
/** 2 px per day of the 364-day year. */
const STRIP_WIDTH_PX = 728;

const POINTS = [
  { ts: "2025-12-01T00:00:00Z", value: 0.1 },
  { ts: "2026-06-01T00:00:00Z", value: -0.4 },
  { ts: "2026-11-29T00:00:00Z", value: 0.8 },
];

/**
 * jsdom has no PointerEvent, so testing-library would fire a bare Event and drop `clientX`.
 * A MouseEvent subclass with `pointerId` is enough for the strip's handlers.
 */
class TestPointerEvent extends MouseEvent {
  readonly pointerId: number;
  constructor(type: string, init: MouseEventInit & { pointerId?: number } = {}) {
    super(type, init);
    this.pointerId = init.pointerId ?? 1;
  }
}
const hadPointerEvent = "PointerEvent" in window;

beforeAll(() => {
  if (!hadPointerEvent) vi.stubGlobal("PointerEvent", TestPointerEvent);
});
afterAll(() => {
  vi.unstubAllGlobals();
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function renderStrip(win: ChartWindow = MID) {
  const onPreview = vi.fn<(w: ChartWindow | null) => void>();
  const onCommit = vi.fn<(w: ChartWindow) => void>();
  render(
    <DriftYearStrip
      year={YEAR}
      window={win}
      points={POINTS}
      marks={[{ key: "ep1", left: 0.2, width: 0.05 }]}
      onPreview={onPreview}
      onCommit={onCommit}
    />,
  );
  return { onPreview, onCommit };
}

const shifted = (win: ChartWindow, days: number): ChartWindow => ({
  fromMs: win.fromMs + days * DAY_MS,
  toMs: win.toMs + days * DAY_MS,
});

describe("DriftYearStrip", () => {
  it("shows the window box at the fractions of the year", () => {
    renderStrip();
    expect(screen.getByTestId("year-strip")).toHaveTextContent("Full year");
    const box = screen.getByTestId("year-window");
    expect(box.style.left).toBe("50%");
    expect(box.style.width).toBe("25%");
    expect(box).toHaveAttribute("tabindex", "0");
    expect(screen.getByTestId("year-handle-from").style.left).toBe("50%");
    expect(screen.getByTestId("year-handle-to").style.left).toBe("75%");
    expect(screen.getByTestId("year-line")).toHaveAttribute("d");
    expect(screen.getAllByTestId("year-mark")).toHaveLength(1);
  });

  it("exposes each handle as a slider with a date as value text", () => {
    renderStrip();
    const from = screen.getByTestId("year-handle-from");
    const to = screen.getByTestId("year-handle-to");
    expect(from).toHaveAttribute("role", "slider");
    expect(from).toHaveAccessibleName("Window start");
    expect(from).toHaveAttribute("aria-valuenow", String(MID.fromMs));
    expect(from).toHaveAttribute("aria-valuemin", String(YEAR.fromMs));
    expect(from).toHaveAttribute("aria-valuetext", "2026-06-01");
    expect(to).toHaveAttribute("role", "slider");
    expect(to).toHaveAccessibleName("Window end");
    expect(to).toHaveAttribute("aria-valuenow", String(MID.toMs));
    expect(to).toHaveAttribute("aria-valuemax", String(YEAR.toMs));
    expect(to).toHaveAttribute("aria-valuetext", "2026-08-31");
  });

  it("moves the right handle one day on ArrowRight and seven on Shift+ArrowRight", () => {
    const { onCommit } = renderStrip();
    const to = screen.getByTestId("year-handle-to");
    fireEvent.keyDown(to, { key: "ArrowRight" });
    expect(onCommit).toHaveBeenLastCalledWith({ fromMs: MID.fromMs, toMs: MID.toMs + DAY_MS });
    fireEvent.keyDown(to, { key: "ArrowRight", shiftKey: true });
    expect(onCommit).toHaveBeenLastCalledWith({ fromMs: MID.fromMs, toMs: MID.toMs + 7 * DAY_MS });
    expect(onCommit).toHaveBeenCalledTimes(2);
  });

  it("moves the whole window seven days on ArrowLeft on the box", () => {
    const { onCommit, onPreview } = renderStrip();
    fireEvent.keyDown(screen.getByTestId("year-window"), { key: "ArrowLeft" });
    expect(onCommit).toHaveBeenCalledTimes(1);
    expect(onCommit).toHaveBeenCalledWith(shifted(MID, -7));
    expect(onPreview).not.toHaveBeenCalled();
  });

  it("stops at the year edge and at seven days", () => {
    // The last 13 weeks: the right edge is the year's end.
    const atEnd: ChartWindow = { fromMs: YEAR.toMs - 91 * DAY_MS, toMs: YEAR.toMs };
    const first = renderStrip(atEnd);
    fireEvent.keyDown(screen.getByTestId("year-handle-to"), { key: "ArrowRight" });
    expect(first.onCommit).toHaveBeenLastCalledWith(atEnd);
    fireEvent.keyDown(screen.getByTestId("year-window"), { key: "ArrowRight" });
    expect(first.onCommit).toHaveBeenLastCalledWith(atEnd);
    cleanup();

    // A 7-day window cannot shrink further from either edge.
    const week: ChartWindow = { fromMs: MID.fromMs, toMs: MID.fromMs + 7 * DAY_MS };
    const second = renderStrip(week);
    fireEvent.keyDown(screen.getByTestId("year-handle-to"), { key: "ArrowLeft", shiftKey: true });
    expect(second.onCommit).toHaveBeenLastCalledWith(week);
    fireEvent.keyDown(screen.getByTestId("year-handle-from"), { key: "ArrowRight" });
    expect(second.onCommit).toHaveBeenLastCalledWith(week);
  });

  it("previews while dragging and commits once on release", () => {
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue(
      new DOMRect(0, 0, STRIP_WIDTH_PX, 48),
    );
    const { onPreview, onCommit } = renderStrip();
    const box = screen.getByTestId("year-window");

    // A press and release without a move commits nothing.
    fireEvent.pointerDown(box, { clientX: 300, pointerId: 1 });
    fireEvent.pointerUp(box, { clientX: 300, pointerId: 1 });
    expect(onCommit).not.toHaveBeenCalled();

    fireEvent.pointerDown(box, { clientX: 300, pointerId: 1 });
    fireEvent.pointerMove(box, { clientX: 314, pointerId: 1 }); // 14 px = 7 days
    expect(onPreview).toHaveBeenLastCalledWith(shifted(MID, 7));
    fireEvent.pointerMove(box, { clientX: 320, pointerId: 1 }); // 20 px = 10 days
    expect(onPreview).toHaveBeenLastCalledWith(shifted(MID, 10));
    expect(onPreview).toHaveBeenCalledTimes(2);
    expect(onCommit).not.toHaveBeenCalled();

    fireEvent.pointerUp(box, { clientX: 320, pointerId: 1 });
    expect(onCommit).toHaveBeenCalledTimes(1);
    expect(onCommit).toHaveBeenCalledWith(shifted(MID, 10));
    expect(onPreview).toHaveBeenCalledTimes(2);
  });

  it("drops the preview on pointercancel and commits nothing", () => {
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue(
      new DOMRect(0, 0, STRIP_WIDTH_PX, 48),
    );
    const { onPreview, onCommit } = renderStrip();
    const box = screen.getByTestId("year-window");

    fireEvent.pointerDown(box, { clientX: 300, pointerId: 1 });
    fireEvent.pointerMove(box, { clientX: 314, pointerId: 1 });
    expect(onPreview).toHaveBeenLastCalledWith(shifted(MID, 7));
    fireEvent.pointerCancel(box, { pointerId: 1 });
    expect(onPreview).toHaveBeenCalledTimes(2);
    expect(onPreview).toHaveBeenLastCalledWith(null);
    expect(onCommit).not.toHaveBeenCalled();

    // The drag is closed: a later move previews nothing.
    fireEvent.pointerMove(box, { clientX: 340, pointerId: 1 });
    expect(onPreview).toHaveBeenCalledTimes(2);
    expect(onCommit).not.toHaveBeenCalled();

    // A press cancelled before any move calls neither.
    onPreview.mockClear();
    fireEvent.pointerDown(box, { clientX: 300, pointerId: 1 });
    fireEvent.pointerCancel(box, { pointerId: 1 });
    expect(onPreview).not.toHaveBeenCalled();
    expect(onCommit).not.toHaveBeenCalled();
  });

  it("treats a lost pointer capture as a cancel", () => {
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue(
      new DOMRect(0, 0, STRIP_WIDTH_PX, 48),
    );
    const { onPreview, onCommit } = renderStrip();
    const box = screen.getByTestId("year-window");

    fireEvent.pointerDown(box, { clientX: 300, pointerId: 1 });
    fireEvent.pointerMove(box, { clientX: 320, pointerId: 1 });
    expect(onPreview).toHaveBeenLastCalledWith(shifted(MID, 10));
    fireEvent.lostPointerCapture(box, { pointerId: 1, bubbles: true });
    expect(onPreview).toHaveBeenCalledTimes(2);
    expect(onPreview).toHaveBeenLastCalledWith(null);
    expect(onCommit).not.toHaveBeenCalled();

    fireEvent.pointerMove(box, { clientX: 340, pointerId: 1 });
    expect(onPreview).toHaveBeenCalledTimes(2);
    expect(onCommit).not.toHaveBeenCalled();
  });

  it("ignores a lost pointer capture after a release", () => {
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue(
      new DOMRect(0, 0, STRIP_WIDTH_PX, 48),
    );
    const { onPreview, onCommit } = renderStrip();
    const box = screen.getByTestId("year-window");

    fireEvent.pointerDown(box, { clientX: 300, pointerId: 1 });
    fireEvent.pointerMove(box, { clientX: 320, pointerId: 1 });
    fireEvent.pointerUp(box, { clientX: 320, pointerId: 1 });
    // A browser fires lostpointercapture after every release.
    fireEvent.lostPointerCapture(box, { pointerId: 1, bubbles: true });

    expect(onCommit).toHaveBeenCalledTimes(1);
    expect(onCommit).toHaveBeenCalledWith(shifted(MID, 10));
    expect(onPreview).toHaveBeenCalledTimes(1);
    expect(onPreview).not.toHaveBeenCalledWith(null);
  });
});

import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { DriftHeadlineNumbers } from "@/features/drift-watch/components/DriftHeadlineNumbers";
import type { ChartMode } from "@/features/drift-watch/lib/driftChartData";
import { DASH, formatDate, formatTs } from "@/features/drift-watch/lib/driftFormat";
import type { GapNow } from "@/features/drift-watch/lib/driftHeadline";

const END = Date.parse("2026-12-27T23:00:00Z");
const FIRST_DETECTED = "2026-12-10T06:00:00Z";
const DAY = 24 * 3_600_000;

interface Props {
  readonly mode?: ChartMode;
  readonly gap?: Partial<GapNow>;
  readonly direction?: string | null;
  readonly speedPerDay?: number | null;
  readonly speedPending?: boolean;
  readonly windowEndMs?: number | null;
}

function mount({
  mode = "paired",
  gap = {},
  direction = "-",
  speedPerDay = 0.12,
  speedPending,
  windowEndMs,
}: Props = {}) {
  render(
    <DriftHeadlineNumbers
      mode={mode}
      unit="u"
      gap={{ value: 3.8, critical: false, endMs: END, ...gap }}
      days={17}
      speedPerDay={speedPerDay}
      speedPending={speedPending}
      ongoing
      episode={direction ? { direction, first_detected_ts: FIRST_DETECTED } : null}
      windowEndMs={windowEndMs}
    />,
  );
}

afterEach(cleanup);

describe("DriftHeadlineNumbers", () => {
  it("captions the gap with the date of the end of the data", () => {
    mount();
    expect(screen.getByTestId("headline-gap-caption").textContent).toBe(
      `gap at end of data, ${formatDate(END)} (target vs reference)`,
    );
    cleanup();

    mount({ mode: "deviation" });
    expect(screen.getByTestId("headline-gap-caption").textContent).toBe(
      `deviation at end of data, ${formatDate(END)} (from normal)`,
    );
    cleanup();

    // Without an end of data: the words without a date.
    mount({ gap: { value: null, endMs: null } });
    expect(screen.getByTestId("headline-gap-caption").textContent).toBe(
      "gap at end of data (target vs reference)",
    );
  });

  it("adds a muted line when the gap is opposite to the episode direction", () => {
    mount({ direction: "-", gap: { value: 3.8 } });
    const line = screen.getByTestId("headline-gap-opposite");
    expect(line.textContent).toBe(
      `opposite to the episode (down): gap has reversed since ${formatDate(FIRST_DETECTED)}`,
    );
    expect(line).toHaveClass("text-text-muted");
    cleanup();

    mount({ direction: "+", gap: { value: -1 } });
    expect(screen.getByTestId("headline-gap-opposite").textContent).toBe(
      `opposite to the episode (up): gap has reversed since ${formatDate(FIRST_DETECTED)}`,
    );
    cleanup();

    mount({ mode: "deviation", direction: "+", gap: { value: -1 } });
    expect(screen.getByTestId("headline-gap-opposite").textContent).toBe(
      `opposite to the episode (up): deviation has reversed since ${formatDate(FIRST_DETECTED)}`,
    );
  });

  it("adds no line when the gap follows the episode, rounds to zero or there is no episode", () => {
    mount({ direction: "-", gap: { value: -2.1 } });
    expect(screen.getByTestId("headline-gap")).toHaveTextContent("-2.1 u");
    expect(screen.queryByTestId("headline-gap-opposite")).toBeNull();
    cleanup();

    mount({ direction: "-", gap: { value: 0.04 } });
    expect(screen.getByTestId("headline-gap")).toHaveTextContent("+0.0 u");
    expect(screen.queryByTestId("headline-gap-opposite")).toBeNull();
    cleanup();

    mount({ direction: null, gap: { value: 3.8 } });
    expect(screen.getByTestId("headline-gap")).toHaveTextContent("+3.8 u");
    expect(screen.queryByTestId("headline-gap-opposite")).toBeNull();
  });

  it("keeps the gap red only when the 24 h mean absolute deviation reaches the alert floor", () => {
    mount({ direction: "-", gap: { value: 3.8, critical: true } });
    expect(screen.getByTestId("headline-gap-opposite")).toBeInTheDocument();
    const red = screen.getByTestId("headline-gap");
    expect(red).toHaveAttribute("data-critical", "true");
    expect(red).toHaveClass("text-sev-critical");
    cleanup();

    mount({ direction: "-", gap: { value: 3.8, critical: false } });
    expect(screen.getByTestId("headline-gap-opposite")).toBeInTheDocument();
    const calm = screen.getByTestId("headline-gap");
    expect(calm).toHaveAttribute("data-critical", "false");
    expect(calm).not.toHaveClass("text-sev-critical");
  });

  it("adds a line when the end of the data is after the chart window", () => {
    const windowEndMs = END - 4 * DAY;
    mount({ direction: "-", gap: { value: 3.8 }, windowEndMs });
    const line = screen.getByTestId("headline-gap-later");
    expect(line.textContent).toBe(
      `later than the chart below, which ends ${formatTs(windowEndMs)}`,
    );
    expect(line).toHaveClass("text-text-muted");
    expect(screen.getByTestId("headline-gap-caption").textContent).toBe(
      `gap at end of data, ${formatDate(END)} (target vs reference)`,
    );
    expect(screen.getByTestId("headline-gap")).toHaveTextContent("+3.8 u");
    expect(screen.getByTestId("headline-gap-opposite")).toBeInTheDocument();
  });

  it("adds no line when the window holds the end of the data, the gap has no value or no window is given", () => {
    mount({ windowEndMs: END });
    expect(screen.getByTestId("headline-gap-caption")).toBeInTheDocument();
    expect(screen.queryByTestId("headline-gap-later")).toBeNull();
    cleanup();

    mount({ gap: { value: null, endMs: END }, windowEndMs: END - 4 * DAY });
    expect(screen.getByTestId("headline-gap-caption")).toBeInTheDocument();
    expect(screen.queryByTestId("headline-gap-later")).toBeNull();
    cleanup();

    mount({ gap: { value: 3.8, endMs: END } });
    expect(screen.getByTestId("headline-gap-caption")).toBeInTheDocument();
    expect(screen.queryByTestId("headline-gap-later")).toBeNull();
  });

  it("marks the speed as pending until its series has arrived", () => {
    mount({ speedPending: true, speedPerDay: null });
    const pending = screen.getByTestId("headline-speed");
    expect(pending).toHaveAttribute("data-pending", "true");
    expect(pending.textContent).toBe(DASH);
    cleanup();

    mount({ speedPending: false, speedPerDay: 0.12 });
    const ready = screen.getByTestId("headline-speed");
    expect(ready).toHaveAttribute("data-pending", "false");
    expect(ready.textContent).toBe("+0.12 u/day");
  });
});

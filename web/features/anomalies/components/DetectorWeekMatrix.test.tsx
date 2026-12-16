import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { DetectorWeekMatrix } from "@/features/anomalies/components/DetectorWeekMatrix";
import { detectorWeekMatrix, type OverviewSpan } from "@/features/anomalies/lib/episodeOverview";

// The shared vitest setup has no RTL auto-cleanup (see SensorTile.test.tsx).
afterEach(cleanup);

function span(detector: string, start: string): OverviewSpan {
  return { detector, start_ts: start, end_ts: start, verdict: null };
}

// Window spans the ISO weeks of Monday 2026-11-30 and Monday 2026-12-07.
const FROM = "2026-12-01T00:00:00Z";
const TO = "2026-12-10T00:00:00Z";
const SPANS: OverviewSpan[] = [
  span("alpha_one", "2026-12-01T01:00:00Z"),
  span("zeta_watch", "2026-12-02T01:00:00Z"),
  span("zeta_watch", "2026-12-08T01:00:00Z"),
  span("zeta_watch", "2026-12-09T01:00:00Z"),
  span("mid", "2026-12-08T03:00:00Z"),
  span("mid", "2026-12-09T03:00:00Z"),
];
const MATRIX = detectorWeekMatrix(SPANS, FROM, TO);

describe("DetectorWeekMatrix", () => {
  it("renders the rows in the order given by detectorWeekMatrix", () => {
    render(<DetectorWeekMatrix matrix={MATRIX} />);
    const rows = screen.getAllByTestId("detector-week-matrix-row");
    const names = rows.map((r) => within(r).getByRole("rowheader").textContent);
    // zeta_watch (3) first, then mid (2), then alpha_one (1): not alphabetical.
    expect(MATRIX.rows.map((r) => r.detector)).toEqual(["zeta_watch", "mid", "alpha_one"]);
    expect(names).toEqual(["zeta watch", "mid", "alpha one"]);
  });

  it("labels the week columns with their Monday and shows each cell's count", () => {
    render(<DetectorWeekMatrix matrix={MATRIX} />);
    const weeks = screen.getAllByTestId("detector-week-matrix-week").map((th) => th.textContent);
    expect(weeks).toEqual(["2026-11-30", "2026-12-07"]);
    for (const th of screen.getAllByRole("columnheader"))
      expect(th.getAttribute("scope")).toBe("col");
    const [zeta] = screen.getAllByTestId("detector-week-matrix-row");
    if (!zeta) throw new Error("no row");
    const cells = within(zeta).getAllByTestId("detector-week-matrix-cell");
    expect(cells.map((c) => c.textContent)).toEqual(["1", "2"]);
    // 2 is the matrix maximum: darkest level; 1 of 2 → level 2.
    expect(cells[1]?.dataset.level).toBe("4");
    expect(cells[1]?.style.background).toBe("color-mix(in srgb, var(--accent) 95%, transparent)");
    expect(cells[0]?.dataset.level).toBe("2");
  });

  it("shows the total per detector in the total column", () => {
    render(<DetectorWeekMatrix matrix={MATRIX} />);
    expect(screen.getByRole("columnheader", { name: "Total" })).toBeTruthy();
    const totals = screen.getAllByTestId("detector-week-matrix-total").map((td) => td.textContent);
    expect(totals).toEqual(["3", "2", "1"]);
  });

  it("shows an empty state when there are no episodes", () => {
    render(<DetectorWeekMatrix matrix={detectorWeekMatrix([], FROM, TO)} />);
    expect(screen.getByTestId("detector-week-matrix-empty").textContent).toBe(
      "No episodes in this window",
    );
    expect(screen.queryByRole("table")).toBeNull();
  });
});

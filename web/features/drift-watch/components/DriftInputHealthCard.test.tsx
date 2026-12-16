import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { DriftWatchInput } from "@/features/drift-watch/api/driftWatch";
import { DriftInputHealthCard } from "@/features/drift-watch/components/DriftInputHealthCard";

const input = (id: string, extra: Partial<DriftWatchInput> = {}): DriftWatchInput =>
  ({
    input_id: id,
    kind: "paired_probes",
    target_channel: `chan_${id}`,
    status: "armed",
    status_reason: "",
    updated_at: "2026-12-01T00:00:00+00:00",
    ...extra,
  }) as DriftWatchInput;

const FIVE = ["in1", "in2", "in3", "in4", "in5"].map((id) => input(id));

function rowIds(): string[] {
  return screen.getAllByTestId("input-health-row").map((row) => row.dataset.inputId ?? "");
}

function renderCard(props: Partial<Parameters<typeof DriftInputHealthCard>[0]> = {}) {
  const onOpenInput = vi.fn();
  const view = render(
    <DriftInputHealthCard
      inputs={FIVE}
      isLoading={false}
      error={null}
      onOpenInput={onOpenInput}
      {...props}
    />,
  );
  return { onOpenInput, ...view };
}

afterEach(cleanup);

describe("DriftInputHealthCard", () => {
  it("shows the first three inputs and expands to all", () => {
    renderCard();
    expect(screen.getByTestId("input-health-card").textContent).toContain("Input health");
    expect(rowIds()).toEqual(["in1", "in2", "in3"]);

    const expander = screen.getByTestId("input-health-expand");
    expect(expander.textContent).toBe("Show all 5 inputs");
    expect(expander.getAttribute("aria-expanded")).toBe("false");

    fireEvent.click(expander);
    expect(rowIds()).toEqual(["in1", "in2", "in3", "in4", "in5"]);
    expect(expander.textContent).toBe("Show fewer");
    expect(expander.getAttribute("aria-expanded")).toBe("true");

    fireEvent.click(expander);
    expect(rowIds()).toEqual(["in1", "in2", "in3"]);
  });

  it("has no expander with three inputs or fewer", () => {
    renderCard({ inputs: FIVE.slice(0, 3) });
    expect(rowIds()).toEqual(["in1", "in2", "in3"]);
    expect(screen.queryByTestId("input-health-expand")).toBeNull();
  });

  it("formats the seven columns and uses an em dash for missing values", () => {
    renderCard({
      inputs: [
        input("full", {
          kind: "virtual_sensor",
          status: "uncalibrated",
          alert_state: "suspended",
          false_alarm_rate: 0.55,
          detection_rate: 0.91,
          oos_count: 2,
          budget: 3,
        }),
        input("bare", { false_alarm_rate: null, detection_rate: null, oos_count: null }),
      ],
    });
    const headers = screen.getAllByRole("columnheader").map((th) => th.textContent);
    expect(headers).toEqual([
      "Channel",
      "Kind",
      "Status",
      "Alert state",
      "False alarms/mo",
      "Detection",
      "Out of sample",
    ]);

    const [full, bare] = screen.getAllByTestId("input-health-row");
    const fullCells = within(full)
      .getAllByRole("cell")
      .map((td) => td.textContent);
    expect(fullCells).toEqual([
      "chan_full",
      "Predicted from other sensors",
      "uncalibrated",
      "suspended",
      "0.55/mo",
      "91%",
      "2 of 3 in 13 weeks",
    ]);
    expect(
      within(full)
        .getByTestId("input-status-chip")
        .querySelector("[data-severity]")
        ?.getAttribute("data-severity"),
    ).toBe("warning");
    expect(
      within(full)
        .getByTestId("input-alert-state")
        .querySelector("[data-severity]")
        ?.getAttribute("data-severity"),
    ).toBe("warning");

    const bareCells = within(bare)
      .getAllByRole("cell")
      .map((td) => td.textContent);
    expect(bareCells).toEqual(["chan_bare", "Paired probes", "armed", "—", "—", "—", "—"]);
    expect(within(bare).queryByTestId("input-alert-state")).toBeNull();
  });

  it("calls onOpenInput with the input id", () => {
    const { onOpenInput } = renderCard({ openInputId: "in2" });
    const second = screen.getAllByTestId("input-health-row")[1];
    fireEvent.click(within(second).getByTestId("input-open"));
    expect(onOpenInput).toHaveBeenCalledTimes(1);
    expect(onOpenInput).toHaveBeenCalledWith("in2");

    const rows = screen.getAllByTestId("input-health-row");
    expect(rows[1].dataset.open).toBe("true");
    expect(rows[1].className).toContain("bg-accent-soft");
    expect(rows[0].dataset.open).toBeUndefined();
    expect(rows[0].className).not.toContain("bg-accent-soft");
  });

  it("starts expanded when expandInputId is outside the first three", () => {
    renderCard({ expandInputId: "in5" });
    expect(rowIds()).toEqual(["in1", "in2", "in3", "in4", "in5"]);
    expect(screen.getByTestId("input-health-expand").getAttribute("aria-expanded")).toBe("true");
    cleanup();

    // Inside the preview: stays collapsed; then the prop moves outside and the card expands.
    const onOpenInput = vi.fn();
    const { rerender } = render(
      <DriftInputHealthCard
        inputs={FIVE}
        isLoading={false}
        error={null}
        onOpenInput={onOpenInput}
        expandInputId="in2"
      />,
    );
    expect(rowIds()).toEqual(["in1", "in2", "in3"]);
    rerender(
      <DriftInputHealthCard
        inputs={FIVE}
        isLoading={false}
        error={null}
        onOpenInput={onOpenInput}
        expandInputId="in4"
      />,
    );
    expect(rowIds()).toEqual(["in1", "in2", "in3", "in4", "in5"]);
  });

  it("shows loading, error and empty states", () => {
    const { rerender } = renderCard({ isLoading: true });
    expect(
      screen.getByTestId("input-health-loading").querySelectorAll(".animate-pulse"),
    ).toHaveLength(2);
    expect(screen.queryAllByTestId("input-health-row")).toHaveLength(0);

    const onOpenInput = vi.fn();
    rerender(
      <DriftInputHealthCard
        inputs={FIVE}
        isLoading={false}
        error={new Error("boom 500")}
        onOpenInput={onOpenInput}
      />,
    );
    const alert = screen.getByRole("alert");
    expect(alert.textContent).toBe("Could not load inputs: boom 500");
    expect(alert.className).toContain("text-sev-critical");
    expect(screen.queryAllByTestId("input-health-row")).toHaveLength(0);

    rerender(
      <DriftInputHealthCard inputs={[]} isLoading={false} error={null} onOpenInput={onOpenInput} />,
    );
    expect(screen.getByText("No drift watch inputs found.")).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByTestId("input-health-table")).toBeNull();
  });
});

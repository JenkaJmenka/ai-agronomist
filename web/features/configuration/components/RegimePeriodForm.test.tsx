import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { RegimePeriod } from "@/features/configuration/api/regimePeriods";
import { RegimePeriodForm } from "@/features/configuration/components/RegimePeriodForm";

const PERIOD: RegimePeriod = {
  id: "p-1",
  kind: "no_crop",
  start_date: "2025-01-05",
  end_date: "2025-01-20",
  created_at: "2026-12-01T00:00:00Z",
  updated_at: "2026-12-01T00:00:00Z",
};

function setDate(testId: string, value: string) {
  fireEvent.change(screen.getByTestId(testId), { target: { value } });
}

function confirmSave() {
  fireEvent.click(screen.getByTestId("regime-save-trigger"));
  fireEvent.click(screen.getByTestId("regime-save-confirm"));
}

afterEach(cleanup);

describe("RegimePeriodForm", () => {
  it("saves only after the second confirm step", () => {
    const onSubmit = vi.fn();
    render(<RegimePeriodForm initial={null} onSubmit={onSubmit} isBusy={false} error={null} />);
    setDate("regime-start", "2025-01-05");
    setDate("regime-end", "2025-01-20");
    fireEvent.click(screen.getByTestId("regime-save-trigger"));
    expect(onSubmit).not.toHaveBeenCalled();
    expect(screen.getByText(/Saving re-runs the checks for these dates/)).toBeTruthy();
    fireEvent.click(screen.getByTestId("regime-save-confirm"));
    expect(onSubmit).toHaveBeenCalledTimes(1);
    expect(onSubmit).toHaveBeenCalledWith({
      kind: "empty",
      start_date: "2025-01-05",
      end_date: "2025-01-20",
    });
  });

  it("sends a null end when no end date is ticked", () => {
    const onSubmit = vi.fn();
    render(<RegimePeriodForm initial={null} onSubmit={onSubmit} isBusy={false} error={null} />);
    fireEvent.click(screen.getByTestId("regime-kind-no_crop"));
    setDate("regime-start", "2025-01-05");
    // A value is typed first, then the box is ticked: the typed end must not be sent.
    setDate("regime-end", "2025-01-20");
    fireEvent.click(screen.getByTestId("regime-no-end"));
    confirmSave();
    expect(onSubmit).toHaveBeenCalledWith({
      kind: "no_crop",
      start_date: "2025-01-05",
      end_date: null,
    });
  });

  it("shows the validation text and does not submit", () => {
    const onSubmit = vi.fn();
    render(<RegimePeriodForm initial={null} onSubmit={onSubmit} isBusy={false} error={null} />);
    setDate("regime-start", "2025-01-20");
    setDate("regime-end", "2025-01-05");
    confirmSave();
    expect(onSubmit).not.toHaveBeenCalled();
    expect(screen.getByTestId("regime-form-validation")).toHaveTextContent(
      "The end date is before the start date.",
    );
    expect(screen.getByTestId("regime-form-validation").getAttribute("role")).toBe("alert");
  });

  it("offers delete only when editing", () => {
    const onDelete = vi.fn();
    const { unmount } = render(
      <RegimePeriodForm
        initial={null}
        onSubmit={vi.fn()}
        onDelete={onDelete}
        isBusy={false}
        error={null}
      />,
    );
    expect(screen.queryByTestId("regime-delete-trigger")).toBeNull();
    unmount();

    render(
      <RegimePeriodForm
        initial={PERIOD}
        onSubmit={vi.fn()}
        onDelete={onDelete}
        isBusy={false}
        error={null}
      />,
    );
    fireEvent.click(screen.getByTestId("regime-delete-trigger"));
    expect(onDelete).not.toHaveBeenCalled();
    expect(screen.getByText(/Deleting re-runs the checks for these dates/)).toBeTruthy();
    fireEvent.click(screen.getByTestId("regime-delete-confirm"));
    expect(onDelete).toHaveBeenCalledTimes(1);
  });

  it("shows a server error", () => {
    const text = "regime_period_overlap: overlaps period p-9";
    render(<RegimePeriodForm initial={PERIOD} onSubmit={vi.fn()} isBusy={false} error={text} />);
    const alert = screen.getByTestId("regime-form-error");
    expect(alert).toHaveTextContent(text);
    expect(alert.getAttribute("role")).toBe("alert");
  });
});

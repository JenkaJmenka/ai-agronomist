import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ExplanationLine } from "@/features/anomalies/components/ExplanationLine";

afterEach(cleanup);

describe("ExplanationLine", () => {
  it("shows the cause label and a confidence chip when explained", () => {
    render(
      <ExplanationLine
        episode={{
          record_id: "r1",
          explanation_status: "explained",
          likely_cause_label: "Vent stuck closed",
          explanation_confidence: "high",
        }}
        onOpen={vi.fn()}
      />,
    );
    expect(screen.getByText("Vent stuck closed")).toBeTruthy();
    const chip = screen.getByText("high");
    expect(chip.getAttribute("data-severity")).toBe("unclassified");
  });

  it("shows 'Cause unknown' for unknown", () => {
    render(<ExplanationLine episode={{ record_id: "r1", explanation_status: "unknown" }} />);
    expect(screen.getByText("Cause unknown")).toBeTruthy();
  });

  it("shows 'Cause unknown' for failed", () => {
    render(<ExplanationLine episode={{ record_id: "r1", explanation_status: "failed" }} />);
    expect(screen.getByText("Cause unknown")).toBeTruthy();
  });

  it("shows 'Explanation pending' for pending", () => {
    render(<ExplanationLine episode={{ record_id: "r1", explanation_status: "pending" }} />);
    expect(screen.getByText("Explanation pending")).toBeTruthy();
  });

  it("renders nothing without a status", () => {
    const { container } = render(<ExplanationLine episode={{ record_id: "r1" }} />);
    expect(container.innerHTML).toBe("");
  });

  it("opens the detail on click without toggling the parent <details>", () => {
    const onOpen = vi.fn();
    const { container } = render(
      <details>
        <summary>
          <ExplanationLine
            episode={{ record_id: "r1", explanation_status: "unknown" }}
            onOpen={onOpen}
          />
        </summary>
        body
      </details>,
    );
    const details = container.querySelector("details");
    expect(details?.open).toBe(false);
    fireEvent.click(screen.getByTestId("explanation-line"));
    expect(onOpen).toHaveBeenCalledWith("r1");
    expect(details?.open).toBe(false);
  });

  it("shows an 'AI conclusion' label and a view hint only when clickable", () => {
    const ep = { record_id: "r1", explanation_status: "unknown" as const };
    const { rerender } = render(<ExplanationLine episode={ep} onOpen={vi.fn()} />);
    expect(screen.getByText("AI conclusion")).toBeTruthy();
    expect(screen.getByTestId("explanation-open-hint")).toBeTruthy();
    rerender(<ExplanationLine episode={ep} />);
    expect(screen.queryByTestId("explanation-open-hint")).toBeNull();
  });
});

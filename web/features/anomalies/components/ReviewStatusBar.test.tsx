import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { ReviewStatusBar } from "@/features/anomalies/components/ReviewStatusBar";

// The shared vitest setup has no RTL auto-cleanup (see SensorTile.test.tsx).
afterEach(cleanup);

describe("ReviewStatusBar", () => {
  it("renders the four labels with their counts", () => {
    render(<ReviewStatusBar counts={{ real: 3, false: 5, unclear: 1, notReviewed: 11 }} />);
    expect(screen.getByTestId("review-status-real").textContent).toBe("Real3");
    expect(screen.getByTestId("review-status-false").textContent).toBe("False5");
    expect(screen.getByTestId("review-status-unclear").textContent).toBe("Unclear1");
    expect(screen.getByTestId("review-status-not-reviewed").textContent).toBe("Not reviewed11");
  });

  it("sizes each segment in proportion to its count, with its verdict colour", () => {
    render(<ReviewStatusBar counts={{ real: 1, false: 2, unclear: 0, notReviewed: 5 }} />);
    const real = screen.getByTestId("review-status-segment-real");
    const falseSeg = screen.getByTestId("review-status-segment-false");
    const notReviewed = screen.getByTestId("review-status-segment-not-reviewed");
    expect(real.style.width).toBe("12.5%");
    expect(falseSeg.style.width).toBe("25%");
    expect(notReviewed.style.width).toBe("62.5%");
    expect(real.style.background).toBe("var(--sev-critical)");
    expect(falseSeg.style.background).toBe("var(--sev-ok)");
    expect(notReviewed.style.background).toBe("var(--chart-8)");
    // A zero count draws no segment.
    expect(screen.queryByTestId("review-status-segment-unclear")).toBeNull();
  });

  it("shows an empty track and four zeros when there are no episodes", () => {
    render(<ReviewStatusBar counts={{ real: 0, false: 0, unclear: 0, notReviewed: 0 }} />);
    const track = screen.getByTestId("review-status-track");
    expect(track.children).toHaveLength(0);
    for (const key of ["real", "false", "unclear", "not-reviewed"]) {
      const item = screen.getByTestId(`review-status-${key}`);
      expect(within(item).getByText("0")).toBeTruthy();
    }
  });
});

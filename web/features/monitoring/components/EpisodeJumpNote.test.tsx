import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { EpisodeJumpNote } from "@/features/monitoring/components/EpisodeJumpNote";

afterEach(cleanup);

describe("EpisodeJumpNote", () => {
  it("names the span and calls onClear", () => {
    const onClear = vi.fn();
    render(
      <EpisodeJumpNote
        from="2026-06-02T00:00:00.000Z"
        to="2026-06-02T04:30:00.000Z"
        onClear={onClear}
      />,
    );
    expect(screen.getByTestId("episode-jump-note").textContent).toContain(
      "Episode from the alert: 2026-06-02T00:00 to 2026-06-02T04:30",
    );
    expect(onClear).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId("episode-jump-clear"));
    expect(onClear).toHaveBeenCalledTimes(1);
  });
});

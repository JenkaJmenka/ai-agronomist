import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import type { KbChunkEvent } from "@/features/kb-review/api/kbReview";
import { ChunkHistory } from "@/features/kb-review/components/ChunkHistory";

afterEach(cleanup);

function event(created_at: string, reviewer_id: string): KbChunkEvent {
  return {
    action: "approve",
    previous_status: "unreviewed",
    new_status: "reviewed",
    reviewer_id,
    text_hash: "abc123",
    note: null,
    created_at,
  };
}

describe("ChunkHistory (ADR-070 D6)", () => {
  it("sorts by time when offsets differ", () => {
    // A is 07:00 UTC, B is 08:00 UTC: B is newer, though the text of A sorts later.
    const a = event("2026-12-10T09:00:00+02:00", "a@example.org");
    const b = event("2026-12-10T08:00:00Z", "b@example.org");
    for (const history of [
      [a, b],
      [b, a],
    ]) {
      render(<ChunkHistory history={history} />);
      const rows = screen.getAllByTestId("kb-history-event");
      expect(rows).toHaveLength(2);
      expect(rows[0]?.textContent).toContain("b@example.org");
      cleanup();
    }
  });

  it("falls back to the text order for a value that is not a date", () => {
    expect(Number.isNaN(Date.parse("zzz"))).toBe(true);
    expect(Number.isNaN(Date.parse("aaa"))).toBe(true);
    const z = event("zzz", "z@example.org");
    const y = event("aaa", "y@example.org");
    for (const history of [
      [z, y],
      [y, z],
    ]) {
      render(<ChunkHistory history={history} />);
      const rows = screen.getAllByTestId("kb-history-event");
      expect(rows).toHaveLength(2);
      expect(rows[0]?.textContent).toContain("zzz");
      expect(rows[1]?.textContent).toContain("aaa");
      cleanup();
    }
  });
});

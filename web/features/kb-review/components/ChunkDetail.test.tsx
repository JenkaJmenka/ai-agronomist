import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import type { KbChunk, KbChunkEvent } from "@/features/kb-review/api/kbReview";
import { ChunkDetail } from "@/features/kb-review/components/ChunkDetail";

afterEach(cleanup);

function chunk(overrides: Partial<KbChunk> = {}): KbChunk {
  return {
    id: "17",
    chunk_id: "fault_patterns/flat-humidity#rest-at-limit",
    scope: "shared",
    greenhouse_id: null,
    collection: "fault_patterns",
    title: "A flat humidity reading at the physical limit",
    source: "Wageningen, Greenhouse Horticulture, ch. 4",
    licence: "unknown",
    licence_status: "checked",
    text_origin: "verbatim",
    language: "en",
    crop: "tomato",
    stage: "flowering",
    detector: "flatline",
    sensor_type: "relative_humidity",
    version: 2,
    review_status: "unreviewed",
    reviewed_by: null,
    review_date: null,
    stale_review: false,
    text_hash: "abc123",
    updated_at: "2026-12-14T10:00:00Z",
    body: "First line.\nSecond line.",
    ...overrides,
  };
}

const EVENTS: KbChunkEvent[] = [
  {
    action: "reject",
    previous_status: "unreviewed",
    new_status: "rejected",
    reviewer_id: "older@example.org",
    text_hash: "abc123",
    note: "wrong unit",
    created_at: "2026-12-01T09:00:00Z",
  },
  {
    action: "approve",
    previous_status: "rejected",
    new_status: "reviewed",
    reviewer_id: "newer@example.org",
    text_hash: "abc123",
    note: null,
    created_at: "2026-12-10T09:00:00Z",
  },
];

describe("ChunkDetail", () => {
  it("renders a body with <script> and a Markdown heading as literal text", () => {
    const body = "# Heading one\n## Heading two\n<script>window.x = 1</script>\n<h1>raw</h1>";
    render(<ChunkDetail chunk={chunk({ body })} history={[]} />);
    const container = screen.getByTestId("kb-chunk-body");
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("h1")).toBeNull();
    expect(container.querySelector("h2")).toBeNull();
    // The characters are all there, line breaks included.
    expect(container.textContent).toBe(body);
    expect(container.childElementCount).toBe(0);
  });

  it("reads `any` for an empty crop and stage, and shows set values as they are", () => {
    render(<ChunkDetail chunk={chunk({ crop: "", stage: null })} history={[]} />);
    expect(screen.getByTestId("kb-chunk-crop").textContent).toBe("any");
    expect(screen.getByTestId("kb-chunk-stage").textContent).toBe("any");
    expect(screen.getByTestId("kb-chunk-detector").textContent).toBe("flatline");
  });

  it("renders `No decisions yet` for a chunk without history", () => {
    render(<ChunkDetail chunk={chunk()} history={[]} />);
    expect(screen.getByTestId("kb-history-empty").textContent).toBe("No decisions yet");
    expect(screen.queryByTestId("kb-history")).toBeNull();
  });

  it("lists the history newest first", () => {
    render(<ChunkDetail chunk={chunk()} history={EVENTS} />);
    expect(screen.queryByText("No decisions yet")).toBeNull();
    const rows = screen.getAllByTestId("kb-history-event");
    expect(rows).toHaveLength(2);
    expect(rows[0]?.textContent).toContain("newer@example.org");
    expect(rows[1]?.textContent).toContain("wrong unit");
  });

  it("marks a stale review and leaves the mark out otherwise", () => {
    const { unmount } = render(<ChunkDetail chunk={chunk({ stale_review: true })} history={[]} />);
    expect(screen.getByTestId("kb-stale-review").textContent).toBe("Text changed after review");
    unmount();
    render(<ChunkDetail chunk={chunk({ stale_review: false })} history={[]} />);
    expect(screen.queryByTestId("kb-stale-review")).toBeNull();
  });

  it("shows the licence warning only for an unchecked licence", () => {
    const { unmount } = render(
      <ChunkDetail chunk={chunk({ licence_status: "unchecked" })} history={[]} />,
    );
    expect(screen.getByTestId("kb-licence-warning").textContent).toContain(
      "Licence not checked. Not for customer use.",
    );
    unmount();
    render(<ChunkDetail chunk={chunk({ licence_status: "checked" })} history={[]} />);
    expect(screen.queryByTestId("kb-licence-warning")).toBeNull();
  });
});

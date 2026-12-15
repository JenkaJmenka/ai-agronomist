import { afterEach, describe, expect, it, vi } from "vitest";

/**
 * `isKbReviewer` (ADR-070 D4): both sides of the email match are trimmed and
 * lowercased. `pg` is mocked with a recording `query`; no socket is opened
 * and no `AUTH_DATABASE_URL` is needed.
 */
const { query } = vi.hoisted(() => ({ query: vi.fn() }));

vi.mock("pg", () => ({
  Pool: class {
    query = query;
  },
}));

import { isKbReviewer } from "./db";

afterEach(() => {
  query.mockReset();
});

describe("isKbReviewer", () => {
  it("isKbReviewer matches trimmed and lowercased on both sides", async () => {
    query.mockResolvedValueOnce({ rows: [{ "?column?": 1 }] });
    await expect(isKbReviewer("  Reviewer@Example.COM ")).resolves.toBe(true);

    expect(query).toHaveBeenCalledTimes(1);
    const [text, params] = query.mock.calls[0] as [string, unknown[]];
    expect(text).toContain("auth.kb_reviewers");
    expect(text).toMatch(/lower\(btrim\(email\)\)\s*=\s*\$1/);
    expect(params).toEqual(["reviewer@example.com"]);

    query.mockResolvedValueOnce({ rows: [] });
    await expect(isKbReviewer("  Reviewer@Example.COM ")).resolves.toBe(false);
  });

  it("isKbReviewer lets a query error propagate", async () => {
    const failure = new Error("relation does not exist");
    query.mockRejectedValueOnce(failure);
    await expect(isKbReviewer("reviewer@example.com")).rejects.toBe(failure);
  });
});

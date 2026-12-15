import { describe, expect, it } from "vitest";

import { isKbReviewUpstreamPath, kbReviewApiPath } from "./kbReviewPath";

/** ADR-070 D1 (allow-list per segment) and D5 (the generic route's fence). */

const UUID = "3f2b8c1e-9a4d-4e7b-8f1a-2c6d5e4b3a90";

describe("kbReviewApiPath", () => {
  it("kbReviewApiPath builds the path for the three review routes", () => {
    expect(kbReviewApiPath(["chunks"])).toBe("kb/review/chunks");
    expect(kbReviewApiPath(["chunks", UUID])).toBe(`kb/review/chunks/${UUID}`);
    expect(kbReviewApiPath(["chunks", UUID, "decision"])).toBe(`kb/review/chunks/${UUID}/decision`);
  });

  it.each<[string, readonly string[]]>([
    ["an empty list", []],
    ["an empty segment", ["chunks", ""]],
    ["a dot", ["."]],
    ["two dots", [".."]],
    ["a decoded %2F", ["../../health"]],
    ["a decoded %5C", ["..\\..\\x"]],
    ["%2e%2e", ["%2e%2e"]],
    ["..%2F..%2Fhealth", ["..%2F..%2Fhealth"]],
    ["%5C", ["%5C"]],
    ["a dot, a newline and a dot", [".\n."]],
    ["a dot, a tab and a dot", [".\t."]],
    ["a query", ["chunks?x=1"]],
    ["a fragment", ["chunks#x"]],
    ["a space", ["a b"]],
    ["a dot inside", ["a.b"]],
    ["129 letters", ["a".repeat(129)]],
  ])("kbReviewApiPath refuses every segment outside the allow-list: %s", (_label, path) => {
    expect(kbReviewApiPath(path)).toBeNull();
  });
});

describe("isKbReviewUpstreamPath", () => {
  it.each([
    "kb/review",
    "kb/review/chunks",
    "kb/review/chunks/1/decision",
    "x/../kb/review/chunks",
    "kb/./review/chunks",
    "kb%2Freview/chunks",
    "kb/review%2Fchunks",
    "kb//review/chunks",
    "KB/Review/chunks",
    "kb/%2e%2e/kb/review/chunks",
    "kb\\review/chunks",
  ])("isKbReviewUpstreamPath is true for every form that reaches the review API: %s", (apiPath) => {
    expect(isKbReviewUpstreamPath(apiPath)).toBe(true);
  });

  it.each([
    "readings/window",
    "kb/reviewers",
    "kb/search",
    "kb",
    "review/chunks",
    "kb/review/../search",
    "inference/upload",
    "kb/%zz",
  ])("isKbReviewUpstreamPath is false for other paths: %s", (apiPath) => {
    expect(isKbReviewUpstreamPath(apiPath)).toBe(false);
  });
});

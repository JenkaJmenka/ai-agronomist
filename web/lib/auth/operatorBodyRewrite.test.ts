import { describe, expect, it } from "vitest";

import {
  decodeOperatorHeader,
  encodeOperatorHeader,
  isOperatorStampedPath,
  overwriteOperatorIdInJsonBody,
} from "./operatorBodyRewrite";

describe("isOperatorStampedPath", () => {
  it.each([
    "greenhouses/gh_1/channels/declaration",
    "greenhouses/gh%20A/detectors/range/mute",
    "greenhouses/gh_1/channel-mapping/runs",
    "greenhouses/gh_1/channel-mapping/proposals/p-1",
    "feedback/mark-anomaly",
    "feedback/episode-verdict",
    "feedback/mark",
    "greenhouses//gh_1/detectors/range/mute/",
    "Greenhouses/gh_1/Detectors/range/MUTE",
  ])("stamps %s", (path) => {
    expect(isOperatorStampedPath(path)).toBe(true);
  });

  it.each([
    "feedback/record-outcome",
    "greenhouses/gh_1/channels",
    "greenhouses/gh_1/detectors",
    "greenhouses/gh_1/channel-mapping/runs/r-1",
    "incidents/store",
  ])("does not stamp %s", (path) => {
    expect(isOperatorStampedPath(path)).toBe(false);
  });
});

describe("overwriteOperatorIdInJsonBody", () => {
  it("overwrites a client operator_id and keeps other fields", () => {
    const raw = JSON.stringify({ operator_id: "spoof", muted: true });
    expect(JSON.parse(overwriteOperatorIdInJsonBody(raw, "anna@example.com"))).toEqual({
      operator_id: "anna@example.com",
      muted: true,
    });
  });

  it("adds operator_id when missing", () => {
    expect(JSON.parse(overwriteOperatorIdInJsonBody("{}", "anna@example.com"))).toEqual({
      operator_id: "anna@example.com",
    });
  });

  it("passes malformed JSON, arrays and empty bodies through unchanged", () => {
    expect(overwriteOperatorIdInJsonBody("{bad", "a")).toBe("{bad");
    expect(overwriteOperatorIdInJsonBody("[1]", "a")).toBe("[1]");
    expect(overwriteOperatorIdInJsonBody("", "a")).toBe("");
  });
});

describe("operator header encoding", () => {
  it("round-trips a non-Latin-1 email", () => {
    const email = "zoë\u{1F600}@example.com";
    expect(decodeOperatorHeader(encodeOperatorHeader(email))).toBe(email);
  });

  it("returns null for a missing or undecodable header", () => {
    expect(decodeOperatorHeader(null)).toBeNull();
    expect(decodeOperatorHeader("")).toBeNull();
    expect(decodeOperatorHeader("%E0%A4%A")).toBeNull();
  });
});

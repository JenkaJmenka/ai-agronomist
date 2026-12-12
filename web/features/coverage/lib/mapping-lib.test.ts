import { describe, expect, it } from "vitest";

import type { MappingRun } from "@/features/coverage/api/mapping";
import { mappingRefetchInterval } from "@/features/coverage/hooks/useMappingRuns";
import { plainMappingError } from "@/features/coverage/lib/mapping-errors";
import { resolveEvidenceRefs } from "@/features/coverage/lib/mapping-refs";

type RunRefs = Pick<MappingRun, "evidence_ref_keys">;

const MAPPED: RunRefs = {
  evidence_ref_keys: { ev1: "a_unknown", ev2: "b_unknown", ev3: "Weather_Wind" },
};

describe("resolveEvidenceRefs", () => {
  it("resolves refs from the run evidence_ref_keys", () => {
    expect(resolveEvidenceRefs(["ev3", "ev1", "ev3", "ev2"], MAPPED)).toEqual([
      { ref: "ev3", channelKey: "Weather_Wind" },
      { ref: "ev1", channelKey: "a_unknown" },
      { ref: "ev2", channelKey: "b_unknown" },
    ]);
    expect(resolveEvidenceRefs(null, MAPPED)).toEqual([]);
  });

  it("a ref missing from the map is other channel", () => {
    expect(resolveEvidenceRefs(["ev4", "ev0", "x1", 3, "ev1"], MAPPED)).toEqual([
      { ref: "ev4", channelKey: null },
      { ref: "ev0", channelKey: null },
      { ref: "x1", channelKey: null },
      { ref: "3", channelKey: null },
      { ref: "ev1", channelKey: "a_unknown" },
    ]);
  });

  it("a run without evidence_ref_keys shows every ref as other channel", () => {
    const expected = [
      { ref: "ev1", channelKey: null },
      { ref: "ev2", channelKey: null },
    ];
    expect(resolveEvidenceRefs(["ev1", "ev2"], { evidence_ref_keys: null })).toEqual(expected);
    expect(resolveEvidenceRefs(["ev1", "ev2"], {})).toEqual(expected);
  });

  it("an inherited key such as constructor is other channel", () => {
    // Bare indexing would return Object.prototype members for these refs.
    const run: RunRefs = { evidence_ref_keys: { ev1: "a_unknown" } };
    const refs = ["constructor", "toString", "__proto__", "hasOwnProperty", "ev1"];
    expect(resolveEvidenceRefs(refs, run)).toEqual([
      { ref: "constructor", channelKey: null },
      { ref: "toString", channelKey: null },
      { ref: "__proto__", channelKey: null },
      { ref: "hasOwnProperty", channelKey: null },
      { ref: "ev1", channelKey: "a_unknown" },
    ]);
  });
});

describe("plainMappingError", () => {
  it("maps API codes to plain words and passes other text through", () => {
    expect(plainMappingError("daily_cap")).toMatch(/daily limit/);
    expect(plainMappingError("run_in_progress")).toMatch(/already being worked on/);
    expect(plainMappingError("Something else (500)")).toBe("Something else (500)");
    expect(plainMappingError("invalid_descriptor:unit_not_allowed")).toBe(
      "The fields do not fit together (unit not allowed). Check them and confirm again.",
    );
    // Prototype keys are not codes: shown as they came.
    expect(plainMappingError("constructor")).toBe("constructor");
    expect(plainMappingError("toString")).toBe("toString");
  });
});

describe("mappingRefetchInterval", () => {
  const run = (status: string): MappingRun => ({
    id: status,
    status,
    created_at: "2026-12-10T08:00:00Z",
    requested_by: "op",
    channel_keys: [],
    proposals: [],
  });

  it("polls every 5 s only while the newest run is pending", () => {
    expect(mappingRefetchInterval({ enabled: true, runs: [run("pending")] })).toBe(5000);
    expect(mappingRefetchInterval({ enabled: true, runs: [run("done"), run("pending")] })).toBe(
      false,
    );
    expect(mappingRefetchInterval({ enabled: true, runs: [] })).toBe(false);
    expect(mappingRefetchInterval(undefined)).toBe(false);
  });
});

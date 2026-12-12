import { describe, expect, it } from "vitest";

import type { SiteChannel } from "@/features/coverage/api/coverage";
import type { MappingProposal, MappingRun } from "@/features/coverage/api/mapping";
import { mappingRefetchInterval } from "@/features/coverage/hooks/useMappingRuns";
import { plainMappingError } from "@/features/coverage/lib/mapping-errors";
import { packKeys, resolveEvidenceRefs } from "@/features/coverage/lib/mapping-refs";

function channel(key: string, role: string, status: string): SiteChannel {
  return { channel_key: key, role, status, declared_by: "adapter" };
}

function proposal(id: number, key: string): MappingProposal {
  return { id, channel_key: key, status: "proposed" };
}

type RunRefs = Pick<MappingRun, "channel_keys" | "proposals">;

const CHANNELS: SiteChannel[] = [
  channel("b_unknown", "unclassified", "unclassified"),
  channel("a_unknown", "unclassified", "unclassified"),
  channel("Kas_1_Temp", "indoor_sensor", "measured"),
  channel("Kas_2_RH", "indoor_sensor", "suspect"),
  channel("Weather_Wind", "exogenous_weather", "measured"),
  channel("Gas_C2H4", "gas", "measured"),
  // Not context: wrong status.
  channel("Old_CO2", "indoor_sensor", "absent"),
];

describe("resolveEvidenceRefs", () => {
  it("numbers targets by key first, then context weather → indoor → other", () => {
    const run: RunRefs = {
      channel_keys: ["b_unknown", "a_unknown"],
      proposals: [proposal(1, "b_unknown"), proposal(2, "a_unknown")],
    };
    expect(packKeys(run, CHANNELS)).toEqual([
      "a_unknown",
      "b_unknown",
      "Weather_Wind",
      "Kas_1_Temp",
      "Kas_2_RH",
      "Gas_C2H4",
    ]);
    expect(resolveEvidenceRefs(["ev2", "ev3", "ev4", "ev6"], run, CHANNELS)).toEqual([
      { ref: "ev2", channelKey: "b_unknown" },
      { ref: "ev3", channelKey: "Weather_Wind" },
      { ref: "ev4", channelKey: "Kas_1_Temp" },
      { ref: "ev6", channelKey: "Gas_C2H4" },
    ]);
  });

  it("sorts by code point like the worker (upper case before lower case)", () => {
    const run: RunRefs = { channel_keys: ["b", "B", "a"], proposals: [] };
    expect(packKeys(run, []).slice(0, 3)).toEqual(["B", "a", "b"]);
  });

  it("keeps a target confirmed since out of the context it never was in", () => {
    // a_unknown was confirmed after the run: it is now a measured indoor sensor.
    const after = CHANNELS.map((c) =>
      c.channel_key === "a_unknown" ? channel("a_unknown", "indoor_sensor", "measured") : c,
    );
    const run: RunRefs = { channel_keys: ["a_unknown"], proposals: [proposal(1, "a_unknown")] };
    expect(resolveEvidenceRefs(["ev1", "ev3"], run, after)).toEqual([
      { ref: "ev1", channelKey: "a_unknown" },
      { ref: "ev3", channelKey: "Kas_1_Temp" },
    ]);
  });

  it("takes targets from the proposals when the run listed more keys than were packed", () => {
    // m_gone was unclassified at POST time but not when the pack was built.
    const run: RunRefs = {
      channel_keys: ["a_unknown", "m_gone"],
      proposals: [proposal(1, "a_unknown")],
    };
    expect(resolveEvidenceRefs(["ev2"], run, CHANNELS)).toEqual([
      { ref: "ev2", channelKey: "Weather_Wind" },
    ]);
  });

  it("keeps a run key without a proposal at its context position (declared before the pack)", () => {
    // m_gone was declared a measured weather channel between the request and the pack,
    // so the worker packed it as context: ev2 m_gone, ev3 Weather_Wind.
    const withGone = [...CHANNELS, channel("m_gone", "exogenous_weather", "measured")];
    const run: RunRefs = {
      channel_keys: ["a_unknown", "m_gone"],
      proposals: [proposal(1, "a_unknown")],
    };
    expect(packKeys(run, withGone)).toEqual([
      "a_unknown",
      "Weather_Wind",
      "m_gone",
      "Kas_1_Temp",
      "Kas_2_RH",
      "Gas_C2H4",
    ]);
    expect(resolveEvidenceRefs(["ev3", "ev4"], run, withGone)).toEqual([
      { ref: "ev3", channelKey: "m_gone" },
      { ref: "ev4", channelKey: "Kas_1_Temp" },
    ]);
  });

  it("caps targets and context at 8 items each", () => {
    const keys = Array.from({ length: 10 }, (_, i) => `t${i}`);
    const run: RunRefs = { channel_keys: keys, proposals: [] };
    const context = Array.from({ length: 10 }, (_, i) =>
      channel(`c${i}`, "indoor_sensor", "measured"),
    );
    const resolved = resolveEvidenceRefs(["ev8", "ev9", "ev16", "ev17"], run, context);
    expect(resolved.map((r) => r.channelKey)).toEqual(["t7", "c0", "c7", null]);
  });

  it("resolves unknown, malformed and non-string refs to null, once each", () => {
    const run: RunRefs = { channel_keys: ["a_unknown"], proposals: [] };
    expect(resolveEvidenceRefs(["ev99", "ev0", "x1", 3, "ev1", "ev1"], run, undefined)).toEqual([
      { ref: "ev99", channelKey: null },
      { ref: "ev0", channelKey: null },
      { ref: "x1", channelKey: null },
      { ref: "3", channelKey: null },
      { ref: "ev1", channelKey: "a_unknown" },
    ]);
    expect(resolveEvidenceRefs(null, run, CHANNELS)).toEqual([]);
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

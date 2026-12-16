import { describe, expect, it } from "vitest";

import type { ChannelVocabulary, SiteChannel } from "@/features/coverage/api/coverage";
import {
  applyQuantity,
  applyRole,
  type Descriptor,
  initialDescriptor,
} from "@/features/coverage/lib/descriptor";
import {
  isLocationValid,
  showLocationColumn,
  sortChannels,
  UNKNOWN_UNIT,
  unitOptions,
} from "@/features/coverage/lib/vocabulary";

const VOCABULARY: ChannelVocabulary = {
  roles: ["indoor_sensor", "exogenous_weather", "gas", "unclassified"],
  roles_without_quantity: ["exogenous_weather", "unclassified"],
  quantities: [
    { quantity: "air_temperature", roles: ["indoor_sensor", "exogenous_weather"], units: ["°C"] },
    { quantity: "co2", roles: ["indoor_sensor"], units: ["ppm"] },
    { quantity: "wind_speed", roles: ["exogenous_weather"], units: ["km/h", "m/s"] },
    { quantity: "c2h4", roles: ["gas"], units: ["ppb", "ppm"] },
  ],
  location_pattern: "(?:compartment|circuit):[A-Za-z0-9_-]{1,32}|meteo",
};

function row(overrides: Partial<SiteChannel>): SiteChannel {
  return {
    channel_key: "k",
    role: "indoor_sensor",
    quantity: "air_temperature",
    unit: "°C",
    location: "compartment:1",
    declared_by: "adapter",
    status: "measured",
    ...overrides,
  };
}

describe("isLocationValid", () => {
  const pattern = VOCABULARY.location_pattern;

  it("accepts an empty location and full matches", () => {
    expect(isLocationValid(pattern, "")).toBe(true);
    expect(isLocationValid(pattern, "compartment:3")).toBe(true);
    expect(isLocationValid(pattern, "meteo")).toBe(true);
  });

  it("is anchored: a partial match or extra text is rejected", () => {
    expect(isLocationValid(pattern, "room 5")).toBe(false);
    expect(isLocationValid(pattern, "meteo station")).toBe(false);
    expect(isLocationValid(pattern, "xcompartment:3")).toBe(false);
  });

  it("leaves an unparseable pattern to the server", () => {
    expect(isLocationValid("(", "anything")).toBe(true);
  });
});

describe("unitOptions", () => {
  it("lists the quantity's units plus unknown", () => {
    expect(unitOptions(VOCABULARY, "wind_speed").map((o) => o.value)).toEqual([
      "km/h",
      "m/s",
      UNKNOWN_UNIT,
    ]);
  });

  it("falls back to unknown alone for no or an unknown quantity", () => {
    expect(unitOptions(VOCABULARY, "").map((o) => o.value)).toEqual([UNKNOWN_UNIT]);
    expect(unitOptions(VOCABULARY, "nope").map((o) => o.value)).toEqual([UNKNOWN_UNIT]);
  });
});

describe("sortChannels", () => {
  it("puts unclassified first, then sorts by key", () => {
    const sorted = sortChannels([
      row({ channel_key: "b" }),
      row({ channel_key: "z", role: "unclassified" }),
      row({ channel_key: "a" }),
    ]);
    expect(sorted.map((c) => c.channel_key)).toEqual(["z", "a", "b"]);
  });
});

describe("descriptor cascades", () => {
  const base: Descriptor = {
    role: "indoor_sensor",
    quantity: "air_temperature",
    unit: "°C",
    location: "compartment:1",
  };

  it("changing role keeps a quantity the new role allows", () => {
    expect(applyRole(VOCABULARY, base, "exogenous_weather")).toEqual({
      ...base,
      role: "exogenous_weather",
    });
  });

  it("changing role replaces a disallowed quantity and resets its unit", () => {
    expect(applyRole(VOCABULARY, base, "gas")).toEqual({
      ...base,
      role: "gas",
      quantity: "c2h4",
      unit: UNKNOWN_UNIT,
    });
  });

  it("unclassified clears quantity, unit and location", () => {
    expect(applyRole(VOCABULARY, base, "unclassified")).toEqual({
      role: "unclassified",
      quantity: "",
      unit: UNKNOWN_UNIT,
      location: "",
    });
  });

  it("changing quantity keeps a unit it offers and drops one it does not", () => {
    const gas: Descriptor = { ...base, role: "gas", quantity: "c2h4", unit: "ppm" };
    expect(applyQuantity(VOCABULARY, gas, "c2h4").unit).toBe("ppm");
    expect(applyQuantity(VOCABULARY, base, "co2").unit).toBe(UNKNOWN_UNIT);
  });
});

describe("initialDescriptor", () => {
  it("seeds a valid stored row unchanged", () => {
    expect(initialDescriptor(VOCABULARY, row({}))).toEqual({
      role: "indoor_sensor",
      quantity: "air_temperature",
      unit: "°C",
      location: "compartment:1",
    });
  });

  it("drops a stored quantity the role does not offer, and its unit", () => {
    const seeded = initialDescriptor(
      VOCABULARY,
      row({ role: "gas", quantity: "Gas_raw_1", unit: "ppm" }),
    );
    expect(seeded.quantity).toBe("");
    expect(seeded.unit).toBe(UNKNOWN_UNIT);
  });

  it("drops a stored unit the quantity does not offer", () => {
    expect(initialDescriptor(VOCABULARY, row({ unit: "°F" })).unit).toBe(UNKNOWN_UNIT);
  });
});

describe("showLocationColumn", () => {
  const at = (channel_key: string, location: string | null) => row({ channel_key, location });

  it("is false for no channels or no locations", () => {
    expect(showLocationColumn([])).toBe(false);
    expect(showLocationColumn([at("a", null), at("b", null)])).toBe(false);
  });

  it("is false when every located channel shares one non-meteo location", () => {
    expect(showLocationColumn([at("a", "compartment:1"), at("b", "compartment:1")])).toBe(false);
    expect(showLocationColumn([at("a", "compartment:1"), at("b", null)])).toBe(false);
  });

  it("is true whenever any channel is on the weather station, even alone", () => {
    expect(showLocationColumn([at("a", "meteo"), at("b", null), at("c", "meteo")])).toBe(true);
    expect(showLocationColumn([at("a", "meteo")])).toBe(true);
  });

  it("is true once two distinct locations exist", () => {
    expect(showLocationColumn([at("a", "compartment:1"), at("b", "compartment:2")])).toBe(true);
    expect(showLocationColumn([at("a", "compartment:1"), at("b", null), at("c", "meteo")])).toBe(
      true,
    );
  });
});

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ChannelVocabulary, SiteChannel } from "@/features/coverage/api/coverage";
import { ChannelRow } from "@/features/coverage/components/ChannelRow";
import { ChannelsSection } from "@/features/coverage/components/ChannelsSection";
import { DetectorsSection } from "@/features/coverage/components/DetectorsSection";
import { QuantitySelect } from "@/features/coverage/components/QuantitySelect";

/** Shape of `vocabulary_payload()` (src/vendors/channel_vocabulary.py), trimmed. */
const VOCABULARY: ChannelVocabulary = {
  roles: ["indoor_sensor", "exogenous_weather", "derived", "gas", "unclassified"],
  roles_without_quantity: ["exogenous_weather", "derived", "unclassified"],
  quantities: [
    { quantity: "air_temperature", roles: ["indoor_sensor", "exogenous_weather"], units: ["°C"] },
    { quantity: "co2", roles: ["indoor_sensor"], units: ["ppm"] },
    { quantity: "wind_speed", roles: ["exogenous_weather"], units: ["km/h", "m/s"] },
    { quantity: "c2h4", roles: ["gas"], units: ["ppb", "ppm"] },
  ],
  location_pattern: "(?:compartment|circuit):[A-Za-z0-9_-]{1,32}|meteo",
};

/** Options for a role, rendered with a valid value (so no "Choose a quantity" placeholder). */
function optionValues(role: string, value = "air_temperature"): string[] {
  render(<QuantitySelect vocabulary={VOCABULARY} role={role} value={value} onChange={vi.fn()} />);
  const select = screen.getByTestId("edit-quantity") as HTMLSelectElement;
  return Array.from(select.options).map((o) => o.value);
}

function channel(overrides: Partial<SiteChannel>): SiteChannel {
  return {
    channel_key: "Kas_1_Temp",
    role: "indoor_sensor",
    quantity: "air_temperature",
    unit: "°C",
    location: "compartment:1",
    declared_by: "adapter",
    status: "measured",
    last_seen: "2026-12-10T08:00:00Z",
    ...overrides,
  };
}

function renderRow(row: SiteChannel) {
  render(
    <table>
      <tbody>
        <ChannelRow channel={row} isOpen={false} onOpen={vi.fn()} />
      </tbody>
    </table>,
  );
  return screen.getByTestId(`channel-row-${row.channel_key}`);
}

afterEach(cleanup);

describe("QuantitySelect", () => {
  it("offers an empty choice for exogenous_weather, plus only its quantities", () => {
    expect(optionValues("exogenous_weather")).toEqual(["", "air_temperature", "wind_speed"]);
  });

  it("offers no empty choice for indoor_sensor, and only its quantities", () => {
    expect(optionValues("indoor_sensor")).toEqual(["air_temperature", "co2"]);
  });

  it("shows a disabled placeholder, not a real option, when a required quantity is unset", () => {
    const gas = "gas";
    render(
      <QuantitySelect vocabulary={VOCABULARY} role={gas} value="raw_gas_key" onChange={vi.fn()} />,
    );
    const select = screen.getByTestId("edit-quantity") as HTMLSelectElement;
    expect(Array.from(select.options).map((o) => o.value)).toEqual(["", "c2h4"]);
    expect(select.options[0].disabled).toBe(true);
    expect(select.options[0]).toHaveTextContent("Choose a quantity");
    expect(select.value).toBe("");
  });
});

describe("ChannelRow", () => {
  it("renders the status chip from the row's status", () => {
    const row = renderRow(channel({ status: "suspect" }));
    const chip = within(row).getByTestId("channel-status");
    expect(chip).toHaveAttribute("data-status", "suspect");
    expect(chip).toHaveTextContent("suspect");
    expect(chip.querySelector("[data-severity]")).toHaveAttribute("data-severity", "warning");
  });

  it("shows the operator badge only when declared_by is operator", () => {
    const operatorRow = renderRow(channel({ channel_key: "a", declared_by: "operator" }));
    expect(within(operatorRow).getByTestId("operator-badge")).toHaveTextContent("set by operator");
    const adapterRow = renderRow(channel({ channel_key: "b", declared_by: "adapter" }));
    expect(within(adapterRow).queryByTestId("operator-badge")).toBeNull();
  });

  it("shows the key with spaces and the unwatched note for an unclassified channel", () => {
    const row = renderRow(
      channel({ role: "unclassified", quantity: null, unit: null, location: null }),
    );
    expect(row).toHaveTextContent("Kas 1 Temp");
    expect(within(row).getByTestId("channel-unwatched")).toHaveTextContent(
      "Not watched until it has a role",
    );
  });
});

describe("ChannelsSection location column", () => {
  function renderSection(rows: SiteChannel[]) {
    render(
      <ChannelsSection
        channels={rows}
        isLoading={false}
        error={null}
        openKey={null}
        onOpen={vi.fn()}
      />,
    );
    return screen.getByTestId("channels-table");
  }

  it("hides the column when every located channel shares one non-meteo location", () => {
    const table = renderSection([
      channel({ channel_key: "a", location: "compartment:1" }),
      channel({ channel_key: "b", location: "compartment:1" }),
      channel({ channel_key: "c", role: "unclassified", location: null }),
    ]);
    expect(
      within(table)
        .getAllByRole("columnheader")
        .map((h) => h.textContent),
    ).toEqual(["Channel", "Role", "Quantity", "Unit", "Status", "Last seen"]);
    expect(within(table).queryByTestId("channel-location")).toBeNull();
    expect(within(screen.getByTestId("channel-row-a")).getAllByRole("cell")).toHaveLength(6);
  });

  it("hides the column when no channel has a location", () => {
    const table = renderSection([
      channel({ channel_key: "a", location: null }),
      channel({ channel_key: "b", location: null }),
    ]);
    expect(within(table).queryByRole("columnheader", { name: "Location" })).toBeNull();
    expect(within(table).queryByTestId("channel-location")).toBeNull();
  });

  it("shows the column when the only located channels are on the weather station", () => {
    const table = renderSection([
      channel({ channel_key: "a", location: null }),
      channel({ channel_key: "b", location: "meteo" }),
    ]);
    expect(within(table).getByRole("columnheader", { name: "Location" })).toBeInTheDocument();
    expect(
      within(screen.getByTestId("channel-row-b")).getByTestId("channel-location"),
    ).toHaveTextContent("meteo");
    expect(
      within(screen.getByTestId("channel-row-a")).getByTestId("channel-location"),
    ).toHaveTextContent("—");
  });

  it("shows the column when two or more distinct locations exist", () => {
    const table = renderSection([
      channel({ channel_key: "a", location: "compartment:1" }),
      channel({ channel_key: "b", location: "meteo" }),
      channel({ channel_key: "c", location: null }),
    ]);
    expect(within(table).getByRole("columnheader", { name: "Location" })).toBeInTheDocument();
    expect(
      within(screen.getByTestId("channel-row-a")).getByTestId("channel-location"),
    ).toHaveTextContent("compartment:1");
    expect(
      within(screen.getByTestId("channel-row-b")).getByTestId("channel-location"),
    ).toHaveTextContent("meteo");
    expect(
      within(screen.getByTestId("channel-row-c")).getByTestId("channel-location"),
    ).toHaveTextContent("—");
  });
});

describe("empty states", () => {
  it("channels section shows the explicit empty text", () => {
    render(
      <ChannelsSection
        channels={[]}
        isLoading={false}
        error={null}
        openKey={null}
        onOpen={vi.fn()}
      />,
    );
    expect(screen.getByTestId("channels-empty")).toHaveTextContent(
      "No channels known for this greenhouse yet. Upload data or connect a live source.",
    );
    expect(screen.queryByTestId("channels-table")).toBeNull();
  });

  it("detectors section shows its empty text and the unwatched-faults line", () => {
    render(<DetectorsSection tenant="t" gh="g" detectors={[]} isLoading={false} error={null} />);
    expect(screen.getByTestId("detectors-empty")).toBeInTheDocument();
    expect(screen.getByTestId("faults-not-watched")).toHaveTextContent(
      "Faults not watched: not available yet (needs the coverage API of ADR-016 P2).",
    );
  });

  it("channels section shows loading, then error, not the empty text", () => {
    const { rerender } = render(
      <ChannelsSection
        channels={undefined}
        isLoading
        error={null}
        openKey={null}
        onOpen={vi.fn()}
      />,
    );
    expect(screen.getByTestId("channels-loading")).toBeInTheDocument();
    expect(screen.queryByTestId("channels-empty")).toBeNull();
    rerender(
      <ChannelsSection
        channels={undefined}
        isLoading={false}
        error={new Error("boom")}
        openKey={null}
        onOpen={vi.fn()}
      />,
    );
    expect(screen.getByTestId("channels-error")).toHaveTextContent("boom");
  });

  it("detectors section shows loading, then error, not the empty text", () => {
    const client = new QueryClient();
    const { rerender } = render(
      <DetectorsSection tenant="t" gh="g" detectors={undefined} isLoading error={null} />,
      {
        wrapper: ({ children }) => (
          <QueryClientProvider client={client}>{children}</QueryClientProvider>
        ),
      },
    );
    expect(screen.getByTestId("detectors-loading")).toBeInTheDocument();
    expect(screen.queryByTestId("detectors-empty")).toBeNull();
    rerender(
      <DetectorsSection
        tenant="t"
        gh="g"
        detectors={undefined}
        isLoading={false}
        error={new Error("down")}
      />,
    );
    expect(screen.getByTestId("detectors-error")).toHaveTextContent("down");
    expect(screen.queryByTestId("detectors-table")).toBeNull();
  });
});

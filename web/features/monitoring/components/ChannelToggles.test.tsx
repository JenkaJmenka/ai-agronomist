import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { ChannelToggles } from "@/features/monitoring/components/ChannelToggles";

afterEach(cleanup);

describe("ChannelToggles", () => {
  it("uses the same display labels as the sensor tiles", () => {
    render(
      <ChannelToggles
        channels={["outdoor_temp", "temperature", "measured_hd"]}
        visible={new Set(["temperature"])}
        onToggle={() => {}}
      />,
    );
    expect(screen.getByRole("checkbox", { name: "Outdoor Temp" })).not.toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Air Temp" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Humidity Deficit" })).toBeInTheDocument();
  });
});

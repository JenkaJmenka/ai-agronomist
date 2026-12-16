import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { ChannelToggles } from "@/features/monitoring/components/ChannelToggles";
import { SensorTiles } from "@/features/monitoring/components/SensorTiles";

afterEach(cleanup);

describe("tile and checkbox swatches", () => {
  it("give each channel the same colour in the same order", () => {
    const channels = ["outdoor_temp", "humidity", "heating_temp"];
    const rows = [
      { timestamp: "2026-06-01T00:00:00Z", outdoor_temp: 1, humidity: 60, heating_temp: 40 },
    ];
    const { container } = render(
      <>
        <SensorTiles
          rows={rows as never}
          channels={channels}
          setpoints={{}}
          isLive={false}
          isStale={false}
          isLoading={false}
        />
        <ChannelToggles channels={channels} visible={new Set(channels)} onToggle={() => {}} />
      </>,
    );
    for (const ch of channels) {
      const tile = screen.getByTestId(`sensor-tile-swatch-${ch}`) as HTMLElement;
      const box = container.querySelector(
        `[data-testid="channel-toggles"] input[data-channel="${ch}"] + span`,
      ) as HTMLElement;
      expect(box).not.toBeNull();
      expect(tile.style.background).toBe(box.style.background);
    }
  });
});

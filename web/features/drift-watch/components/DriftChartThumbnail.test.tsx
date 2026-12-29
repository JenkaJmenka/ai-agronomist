import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { DriftChartThumbnail } from "@/features/drift-watch/components/DriftChartThumbnail";
import { episodeKey } from "@/features/drift-watch/lib/driftSeries";

vi.mock("@/lib/useScope", () => ({
  useScope: vi.fn(() => ({ tenant: "tenant_1", gh: "gh_A" })),
}));

const at = (h: number) => new Date(Date.parse("2026-10-01T00:00:00Z") + h * 3600_000).toISOString();

function series(over: Record<string, unknown> = {}) {
  return {
    input_id: "in_x",
    kind: "paired_probes",
    target_channel: "chan_x",
    unit: "u",
    status: "armed",
    alert_state: "enabled",
    min_shift: 0.3,
    alert_floor: 0.5,
    h: 4,
    window_start: at(0),
    window_end: at(10),
    points: [
      { ts: at(0), target: 21, reference: 20, dev: 1 },
      { ts: at(5), target: 22, reference: 20, dev: 2 },
      { ts: at(10), target: 23, reference: 20, dev: 3 },
    ],
    episodes: [],
    replay_mismatch: 0,
    reason: null,
    ...over,
  };
}

function mount(payload: unknown, focus: { episodeKey: string; episodeTs: string } | null = null) {
  vi.stubGlobal(
    "fetch",
    vi.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve(payload) })),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <DriftChartThumbnail inputId="in_x" channel="chan_x" focus={focus} />
    </QueryClientProvider>,
  );
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("DriftChartThumbnail", () => {
  it("draws two lines and the filled gap for a paired input", async () => {
    mount(series());
    const svg = await screen.findByTestId("drift-thumbnail");
    expect(svg.getAttribute("role")).toBe("img");
    expect(svg.getAttribute("aria-label")).toBe("Drift chart of chan_x, last 13 weeks");
    expect(svg.getAttribute("width")).toBe("100%");
    expect(svg.getAttribute("height")).toBe("120");
    expect(svg.getAttribute("preserveAspectRatio")).toBe("none");

    const target = screen.getByTestId("thumbnail-target");
    const reference = screen.getByTestId("thumbnail-reference");
    expect(target.getAttribute("style")).toContain("var(--chart-1)");
    expect(reference.getAttribute("style")).toContain("var(--chart-2)");
    expect(reference.getAttribute("stroke-dasharray")).toBeTruthy();
    expect(target.getAttribute("vector-effect")).toBe("non-scaling-stroke");
    // Shared range 20..23: the target ends at the top, the reference lies on the bottom.
    expect(target.getAttribute("d")).toMatch(/^M0 \S+ L200 \S+ L400 0$/);
    expect(reference.getAttribute("d")).toBe("M0 114 L200 114 L400 114");

    const area = screen.getByTestId("thumbnail-area");
    expect(area.getAttribute("d")).toMatch(/^M0 .* Z$/);
    expect(area.getAttribute("style")).toContain("var(--sev-warning)");
    expect(screen.queryByTestId("thumbnail-dev")).toBeNull();
    expect(screen.queryByTestId("thumbnail-zero")).toBeNull();
  });

  it("draws the deviation and its zero line for another kind", async () => {
    mount(
      series({
        kind: "virtual_sensor",
        points: [
          { ts: at(0), target: 21, reference: 20, dev: -1 },
          { ts: at(5), target: 22, reference: 20, dev: 1 },
          { ts: at(10), target: 23, reference: 20, dev: 3 },
        ],
      }),
    );
    const svg = await screen.findByTestId("drift-thumbnail");
    expect(svg.getAttribute("data-mode")).toBe("deviation");
    // Range -1..3 over the 114-unit plot: dev = 3 at the top, dev = -1 at the bottom.
    expect(screen.getByTestId("thumbnail-dev").getAttribute("d")).toBe("M0 114 L200 57 L400 0");
    const zero = screen.getByTestId("thumbnail-zero");
    expect(zero.getAttribute("y1")).toBe("85.5");
    expect(zero.getAttribute("style")).toContain("var(--chart-grid)");
    expect(screen.getByTestId("thumbnail-area").getAttribute("d")).toMatch(/Z$/);
    expect(screen.queryByTestId("thumbnail-target")).toBeNull();
    expect(screen.queryByTestId("thumbnail-reference")).toBeNull();
  });

  it("marks the open episode with a ribbon", async () => {
    const episodes = [
      { first_detected_ts: at(4), last_confirmed_ts: at(6), direction: "+", label: null },
      { first_detected_ts: at(8), last_confirmed_ts: at(9), direction: "-", label: null },
    ];
    mount(series({ episodes }), {
      episodeKey: episodeKey("in_x", "+", at(4)),
      episodeTs: at(4),
    });
    await screen.findByTestId("drift-thumbnail");
    const ribbons = screen.getAllByTestId("thumbnail-ribbon");
    expect(ribbons).toHaveLength(1);
    expect(Number(ribbons[0].getAttribute("x"))).toBeCloseTo(160, 5);
    expect(Number(ribbons[0].getAttribute("width"))).toBeCloseTo(80, 5);
    expect(ribbons[0].getAttribute("style")).toContain("var(--sev-warning)");
  });

  it("shows a dash with the reason when there is no data", async () => {
    mount(series({ reason: "not calibrated yet", points: [] }));
    const none = await screen.findByTestId("thumbnail-none");
    expect(none.textContent).toBe("—");
    expect(none.getAttribute("title")).toBe("not calibrated yet");
    expect(screen.queryByTestId("drift-thumbnail")).toBeNull();

    cleanup();
    mount(series({ points: [] }));
    const empty = await screen.findByTestId("thumbnail-none");
    expect(empty.getAttribute("title")).toBe("No data in the last 13 weeks");
    expect(screen.queryByTestId("drift-thumbnail")).toBeNull();
  });
});

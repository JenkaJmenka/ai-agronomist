import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { DriftSparkline } from "@/features/drift-watch/components/DriftSparkline";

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
    window_start: at(0),
    window_end: at(10),
    points: [
      { ts: at(0), dev: 0.1 },
      { ts: at(5), dev: -0.2 },
      { ts: at(10), dev: 0.4 },
    ],
    episodes: [],
    replay_mismatch: 0,
    reason: null,
    ...over,
  };
}

/** The part of a fetch Response the series client reads. */
interface MockResponse {
  readonly ok: boolean;
  readonly json: () => Promise<unknown>;
}

let fetchMock: ReturnType<typeof vi.fn<(url: string, init?: RequestInit) => Promise<MockResponse>>>;

function mount(payload: unknown, children: ReactNode) {
  fetchMock = vi.fn<(url: string, init?: RequestInit) => Promise<MockResponse>>(() =>
    Promise.resolve({ ok: true, json: () => Promise.resolve(payload) }),
  );
  vi.stubGlobal("fetch", fetchMock);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}>{children}</QueryClientProvider>);
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("DriftSparkline", () => {
  it("draws the deviation path with the chart token and the episode span", async () => {
    mount(
      series(),
      <DriftSparkline inputId="in_x" channel="chan_x" spanFrom={at(2)} spanTo={at(4)} />,
    );
    const svg = await screen.findByTestId("drift-sparkline");
    expect(svg.getAttribute("role")).toBe("img");
    expect(svg.getAttribute("aria-label")).toBe("Deviation of chan_x, last 13 weeks");

    const path = screen.getByTestId("sparkline-path");
    expect(path.getAttribute("d") ?? "").toMatch(/^M\S+ \S+ L/);
    expect(path.getAttribute("style") ?? "").toContain("var(--chart-1)");

    const span = screen.getByTestId("sparkline-span");
    expect(Number(span.getAttribute("x"))).toBeCloseTo(48, 5);
    expect(Number(span.getAttribute("width"))).toBeCloseTo(48, 5);
    expect(span.getAttribute("style") ?? "").toContain("var(--sev-warning)");
  });

  it("is 240 by 56", async () => {
    mount(
      series(),
      <DriftSparkline inputId="in_x" channel="chan_x" spanFrom={at(2)} spanTo={at(4)} />,
    );
    const svg = await screen.findByTestId("drift-sparkline");
    expect(svg.getAttribute("width")).toBe("240");
    expect(svg.getAttribute("height")).toBe("56");
    expect(svg.getAttribute("viewBox")).toBe("0 0 240 56");
  });

  it("sends one series request for two sparklines of the same input", async () => {
    mount(
      series(),
      <>
        <DriftSparkline inputId="in_x" channel="chan_x" spanFrom={at(1)} spanTo={at(2)} />
        <DriftSparkline inputId="in_x" channel="chan_x" spanFrom={at(6)} spanTo={at(8)} />
      </>,
    );
    await waitFor(() => expect(screen.getAllByTestId("drift-sparkline")).toHaveLength(2));
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const url = new URL(String(fetchMock.mock.calls[0]?.[0]), "http://x");
    expect(url.pathname).toBe("/api/bff/drift-watch/inputs/tenant_1/gh_A/in_x/series");
    expect(url.searchParams.has("start")).toBe(false);
    expect(url.searchParams.has("end")).toBe(false);
  });

  it("shows a dash when the series has a reason", async () => {
    mount(
      series({ reason: "not calibrated yet", points: [] }),
      <DriftSparkline inputId="in_x" channel="chan_x" spanFrom={at(1)} spanTo={at(2)} />,
    );
    const none = await screen.findByTestId("sparkline-none");
    expect(none.textContent).toBe("—");
    expect(none.getAttribute("title")).toBe("not calibrated yet");
    expect(screen.queryByTestId("drift-sparkline")).toBeNull();
  });
});

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { DriftChartThumbnail } from "@/features/drift-watch/components/DriftChartThumbnail";
import { DriftSparkline } from "@/features/drift-watch/components/DriftSparkline";
import { episodeKey } from "@/features/drift-watch/lib/driftSeries";
import { linePaths } from "@/features/drift-watch/lib/miniChart";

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

/** The vertices of an M/L path. */
function vertices(d: string | null): { x: number; y: number }[] {
  return (d ?? "").split(/(?=[ML])/).map((part) => {
    const [x, y] = part.slice(1).trim().split(" ").map(Number);
    return { x, y };
  });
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

  it("draws the 24 h mean as thin lines with the gap shaded for a 13-week paired series", async () => {
    const hourMs = 3600_000;
    const endMs = Date.parse("2026-11-30T23:00:00Z");
    const startMs = endMs - 13 * 7 * 24 * hourMs;
    const driftFromMs = endMs - 20 * 24 * hourMs;
    const points = [];
    for (let ms = startMs; ms <= endMs; ms += hourMs) {
      const swing = Math.sin((ms / (24 * hourMs)) * 2 * Math.PI);
      const drift = Math.max(0, (ms - driftFromMs) / (24 * hourMs)) * 0.1;
      points.push({
        ts: new Date(ms).toISOString(),
        target: 20 + swing + drift,
        reference: 20 + swing,
      });
    }
    mount(
      series({
        window_start: new Date(startMs).toISOString(),
        window_end: new Date(endMs).toISOString(),
        points,
      }),
    );
    await screen.findByTestId("drift-thumbnail");
    const target = vertices(screen.getByTestId("thumbnail-target").getAttribute("d"));
    const reference = vertices(screen.getByTestId("thumbnail-reference").getAttribute("d"));
    const driftX = ((driftFromMs - startMs) / (endMs - startMs)) * 400;
    const before = target.filter((v) => v.x < driftX);
    expect(before.length).toBeGreaterThan(1000);
    const ys = before.map((v) => v.y);
    expect(Math.max(...ys) - Math.min(...ys)).toBeLessThan(3);
    // Same x in both paths: target and reference agree before the drift.
    const refAt = new Map(reference.map((v) => [v.x, v.y]));
    for (const v of before) expect(Math.abs(v.y - (refAt.get(v.x) ?? Number.NaN))).toBeLessThan(1);
    // At the last vertex the target is far above the reference (smaller y is higher).
    const lastTarget = target.at(-1);
    const lastReference = reference.at(-1);
    expect(lastTarget?.x).toBe(400);
    expect((lastReference?.y ?? 0) - (lastTarget?.y ?? 0)).toBeGreaterThan(10);
    const area = screen.getByTestId("thumbnail-area");
    expect(area.getAttribute("style")).toContain("var(--sev-warning)");
  });

  it("keeps the raw lines for a series of 3 weeks or less", async () => {
    const hourMs = 3600_000;
    const startMs = Date.parse("2026-10-01T00:00:00Z");
    const endMs = startMs + 21 * 24 * hourMs;
    const points = [];
    for (let ms = startMs; ms <= endMs; ms += 6 * hourMs) {
      const swing = Math.sin((ms / (24 * hourMs)) * 2 * Math.PI);
      points.push({ ts: new Date(ms).toISOString(), target: 21 + swing, reference: 20 + swing });
    }
    mount(
      series({
        window_start: new Date(startMs).toISOString(),
        window_end: new Date(endMs).toISOString(),
        points,
      }),
    );
    await screen.findByTestId("drift-thumbnail");
    const raw = linePaths(
      [points.map((p) => p.target), points.map((p) => p.reference)],
      points.map((p) => Date.parse(p.ts)),
      { startMs, endMs },
      400,
      114,
    );
    expect(screen.getByTestId("thumbnail-target").getAttribute("d")).toBe(raw[0]);
    expect(screen.getByTestId("thumbnail-reference").getAttribute("d")).toBe(raw[1]);
    // Starts at the first reading: no 18 h gap as a mean would leave.
    expect(raw[0]).toMatch(/^M0 /);
  });

  it("uses the series the table sparkline loaded and sends no request for an episode inside it", async () => {
    const fetchMock = vi.fn(() =>
      Promise.resolve({ ok: true, json: () => Promise.resolve(series()) }),
    );
    vi.stubGlobal("fetch", fetchMock);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <DriftSparkline inputId="in_x" channel="chan_x" spanFrom={at(4)} spanTo={at(6)} />
        <DriftChartThumbnail
          inputId="in_x"
          channel="chan_x"
          focus={{ episodeKey: episodeKey("in_x", "+", at(4)), episodeTs: at(4) }}
        />
      </QueryClientProvider>,
    );
    expect(await screen.findByTestId("drift-sparkline")).toBeInTheDocument();
    expect(await screen.findByTestId("drift-thumbnail")).toBeInTheDocument();
    await act(() => new Promise<void>((resolve) => setTimeout(resolve, 50)));
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const url = new URL(String((fetchMock.mock.calls[0] as unknown[])[0]), "http://x");
    expect(url.searchParams.has("start")).toBe(false);
  });

  it("asks for 13 weeks around an episode older than the last 13 weeks", async () => {
    const WEEK = 7 * 24 * 3600_000;
    const end = Date.parse(at(10));
    const episodeTs = new Date(end - 20 * WEEK).toISOString();
    // The focused series: a falling deviation over the 13 weeks around the episode.
    const fetchMock = vi.fn((input: string) => {
      const url = new URL(String(input), "http://x");
      const start = url.searchParams.get("start");
      const stop = url.searchParams.get("end");
      const body =
        start && stop
          ? series({
              kind: "virtual_sensor",
              window_start: start,
              window_end: stop,
              points: [
                { ts: start, dev: 3 },
                { ts: episodeTs, dev: 1 },
                { ts: stop, dev: -1 },
              ],
            })
          : series();
      return Promise.resolve({ ok: true, json: () => Promise.resolve(body) });
    });
    vi.stubGlobal("fetch", fetchMock);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <DriftChartThumbnail
          inputId="in_x"
          channel="chan_x"
          focus={{ episodeKey: episodeKey("in_x", "-", episodeTs), episodeTs }}
        />
      </QueryClientProvider>,
    );
    const svg = await screen.findByTestId("drift-thumbnail");
    // Drawn from the focused series (deviation mode), not the shared paired one.
    expect(svg.getAttribute("data-mode")).toBe("deviation");
    expect(fetchMock).toHaveBeenCalledTimes(2);
    const second = new URL(String((fetchMock.mock.calls[1] as unknown[])[0]), "http://x");
    const startMs = Date.parse(second.searchParams.get("start") ?? "");
    const endMs = Date.parse(second.searchParams.get("end") ?? "");
    expect(endMs - startMs).toBe(13 * WEEK);
    expect(startMs).toBeLessThanOrEqual(Date.parse(episodeTs));
    expect(endMs).toBeGreaterThanOrEqual(Date.parse(episodeTs));
  });
});

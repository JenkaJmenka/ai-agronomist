import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { NuqsTestingAdapter, type UrlUpdateEvent } from "nuqs/adapters/testing";
import { createElement, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { DriftWatchView } from "@/features/drift-watch/DriftWatchView";

// ---------------------------------------------------------------------------
// Mocks
// ---------------------------------------------------------------------------

vi.mock("@/lib/useScope", () => ({
  useScope: vi.fn(() => ({ tenant: "tenant_1", gh: "gh_A" })),
}));

vi.mock("@/components/charts/UPlotChart", () => ({ UPlotChart: () => null }));

vi.mock("next/navigation", () => ({
  usePathname: vi.fn(() => "/drift-watch"),
  useSearchParams: vi.fn(() => new URLSearchParams()),
}));

// ---------------------------------------------------------------------------
// Fixtures
// ---------------------------------------------------------------------------

const ARMED_INPUT = {
  input_id: "input-001",
  kind: "paired_probes",
  target_channel: "chan_alpha",
  status: "armed",
  status_reason: "Calibrated on 32 weeks of data",
  updated_at: "2026-10-01T00:00:00Z",
  false_alarm_rate: 0.03,
  detection_rate: 0.91,
};

const SHADOW_INPUT = {
  input_id: "input-002",
  kind: "virtual_sensor",
  target_channel: "chan_beta",
  status: "shadow",
  status_reason: "Only 8 weeks of history",
  updated_at: "2026-10-01T00:00:00Z",
};

const ARMED_EPISODE = {
  input_id: "input-001",
  episode_id: "ep-001",
  target_channel: "chan_alpha",
  direction: "+",
  first_detected_ts: "2026-10-10T08:00:00Z",
  last_confirmed_ts: "2026-10-11T08:00:00Z",
  offset_estimate: 0.42,
  input_status_at_detection: "armed",
  ongoing: true,
  armed: true,
};

const SHADOW_EPISODE = {
  input_id: "input-002",
  episode_id: "ep-002",
  target_channel: "chan_beta",
  direction: "-",
  first_detected_ts: "2026-10-05T12:00:00Z",
  last_confirmed_ts: "2026-10-06T12:00:00Z",
  offset_estimate: -0.15,
  input_status_at_detection: "shadow",
  ongoing: false,
  armed: false,
};

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

let queryClient: QueryClient;
let searchParams = "";
let onUrlUpdate: ReturnType<typeof vi.fn<(event: UrlUpdateEvent) => void>>;

function wrapper({ children }: { children: ReactNode }) {
  return (
    <NuqsTestingAdapter searchParams={searchParams} onUrlUpdate={onUrlUpdate} hasMemory>
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    </NuqsTestingAdapter>
  );
}

/** A 13-week series as the BFF returns it (sparklines and the panel chart). */
const SERIES_PAYLOAD = {
  input_id: "input-001",
  kind: "paired_probes",
  target_channel: "chan_alpha",
  unit: "u",
  status: "armed",
  alert_state: "off",
  min_shift: 0.3,
  alert_floor: 0.5,
  h: 4,
  window_start: "2026-07-16T00:00:00Z",
  window_end: "2026-10-15T00:00:00Z",
  points: [{ ts: "2026-10-10T09:00:00Z", dev: 0.1, s_pos: 1, s_neg: 0 }],
  episodes: [],
  replay_mismatch: 0,
  reason: null,
};

/** Routes by path: /series → a series, /inputs → the inputs list, else the episodes list. */
function routePayload(url: string, inputs: unknown[], episodes: unknown[]): unknown {
  const path = new URL(String(url), "http://x").pathname;
  if (path.endsWith("/series")) return SERIES_PAYLOAD;
  if (path.endsWith("/inputs")) return inputs;
  return episodes;
}

function mockFetch(inputs: unknown[], episodes: unknown[]) {
  const fn = vi.fn((url: string, _init?: RequestInit) =>
    Promise.resolve({
      ok: true,
      json: () => Promise.resolve(routePayload(url, inputs, episodes)),
    }),
  );
  vi.stubGlobal("fetch", fn);
  return fn;
}

/** The last URL the page wrote (onUrlUpdate), or null when it wrote none. */
function lastUrl(): URLSearchParams | null {
  return onUrlUpdate.mock.calls.at(-1)?.[0].searchParams ?? null;
}

/** Clicks a plain cell of the episode row (not a button), which opens the panel. */
function clickRow(row: HTMLElement) {
  const cell = row.querySelector("td");
  if (!cell) throw new Error("row has no cell");
  fireEvent.click(cell);
}

beforeEach(() => {
  searchParams = "";
  onUrlUpdate = vi.fn<(event: UrlUpdateEvent) => void>();
  queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  vi.clearAllMocks();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

async function renderPage() {
  render(createElement(DriftWatchView), { wrapper });
}

describe("DriftWatchView — summary tiles", () => {
  it("shows the four summary tiles from the loaded lists", async () => {
    mockFetch(
      [{ ...ARMED_INPUT, alert_state: "enabled" }, SHADOW_INPUT],
      [ARMED_EPISODE, { ...SHADOW_EPISODE, label: "confirmed_drift" }],
    );
    await renderPage();
    const value = (id: string) =>
      within(screen.getByTestId(id)).getByTestId("drift-tile-value").textContent;
    await waitFor(() => expect(value("drift-tile-inputs")).toBe("2"));
    await waitFor(() => expect(value("drift-tile-ongoing")).toBe("1"));
    expect(value("drift-tile-review")).toBe("1");
    expect(value("drift-tile-alerts")).toBe("1");
    expect(screen.getByTestId("drift-tile-inputs")).toHaveTextContent("armed 1 · shadow 1");
  });
});

describe("DriftWatchView — inputs", () => {
  it("renders an input with its status chip and reason", async () => {
    mockFetch([ARMED_INPUT], []);
    await renderPage();

    await waitFor(() => expect(screen.getAllByTestId("input-health-row")).toHaveLength(1));
    const row = screen.getByTestId("input-health-row");
    expect(within(row).getByTestId("input-open")).toHaveTextContent("chan_alpha");
    expect(within(row).getByTestId("input-status-chip")).toHaveTextContent("armed");

    // The reason moved to the panel's calibration summary.
    fireEvent.click(within(row).getByTestId("input-open"));
    const summary = await screen.findByTestId("drift-input-summary");
    expect(within(summary).getByTestId("input-status-reason")).toHaveTextContent(
      "Calibrated on 32 weeks of data",
    );
  });

  it("renders a shadow input with shadow status chip", async () => {
    mockFetch([SHADOW_INPUT], []);
    await renderPage();

    await waitFor(() => expect(screen.getByTestId("input-health-row")).toBeInTheDocument());
    expect(screen.getByTestId("input-open")).toHaveTextContent("chan_beta");
    const chipWrapper = screen.getByTestId("input-status-chip");
    expect(chipWrapper).toHaveTextContent("shadow");
    // shadow status uses unclassified severity (gray chip)
    const chip = chipWrapper.querySelector("[data-severity]");
    expect(chip).toHaveAttribute("data-severity", "unclassified");
  });

  it("shows three inputs and expands to all", async () => {
    const many = ["a", "b", "c", "d", "e"].map((id) => ({
      ...ARMED_INPUT,
      input_id: `input-${id}`,
      target_channel: `chan_${id}`,
    }));
    mockFetch(many, []);
    await renderPage();

    await waitFor(() => expect(screen.getAllByTestId("input-health-row")).toHaveLength(3));
    const expand = screen.getByTestId("input-health-expand");
    expect(expand).toHaveTextContent("Show all 5 inputs");
    fireEvent.click(expand);
    expect(screen.getAllByTestId("input-health-row")).toHaveLength(5);
  });

  it("opens the panel in input mode from an Input health row", async () => {
    mockFetch([ARMED_INPUT, SHADOW_INPUT], []);
    await renderPage();

    await waitFor(() => expect(screen.getAllByTestId("input-health-row")).toHaveLength(2));
    expect(screen.queryByTestId("drift-panel")).toBeNull();
    fireEvent.click(within(screen.getAllByTestId("input-health-row")[1]).getByTestId("input-open"));

    const panel = await screen.findByTestId("drift-panel");
    expect(within(panel).getByRole("heading")).toHaveTextContent("Input · chan_beta");
    expect(within(panel).getByTestId("drift-series-panel")).toBeInTheDocument();
    expect(within(panel).queryByTestId("feedback-confirmed")).toBeNull();
    const url = lastUrl();
    expect(url?.get("input_id")).toBe("input-002");
    expect(url?.has("episode")).toBe(false);
    expect(url?.has("direction")).toBe(false);
  });
});

describe("DriftWatchView — episodes", () => {
  it("renders an armed episode at full strength and as armed in the panel", async () => {
    mockFetch([ARMED_INPUT], [ARMED_EPISODE]);
    await renderPage();

    await waitFor(() => expect(screen.getByTestId("episodes-table")).toBeInTheDocument());
    const rows = screen.getAllByTestId("drift-episode-row");
    const armedRow = rows.find((r) => r.getAttribute("data-armed") === "true");
    expect(armedRow).toBeDefined();
    expect(armedRow?.className).not.toContain("opacity-60");
    expect(within(armedRow as HTMLElement).getByTestId("episode-input-status")).toHaveTextContent(
      "armed",
    );

    clickRow(armedRow as HTMLElement);
    const panel = await screen.findByTestId("drift-panel");
    const details = within(panel).getByTestId("drift-episode-details");
    expect(within(panel).getByTestId("episode-alerting").textContent).toBe("armed");
    expect(details).not.toHaveTextContent("Shadow (informational)");
  });

  it("renders a shadow episode with Shadow chip and reduced opacity", async () => {
    searchParams = "?driftShow=all";
    mockFetch([SHADOW_INPUT], [SHADOW_EPISODE]);
    await renderPage();

    await waitFor(() => expect(screen.getByTestId("episodes-table")).toBeInTheDocument());
    const rows = screen.getAllByTestId("drift-episode-row");
    const shadowRow = rows.find((r) => r.getAttribute("data-armed") === "false");
    expect(shadowRow).toBeDefined();
    const chip = within(shadowRow as HTMLElement)
      .getByTestId("episode-input-status")
      .querySelector("[data-severity]");
    expect(chip).toHaveTextContent("shadow");
    expect(chip).toHaveAttribute("data-severity", "unclassified");
    // Shadow rows are visually quieter — opacity-60 class applied
    expect(shadowRow?.className).toContain("opacity-60");

    clickRow(shadowRow as HTMLElement);
    expect(await screen.findByTestId("drift-episode-details")).toHaveTextContent(
      "Shadow (informational)",
    );
  });

  it("renders armed and shadow episodes with distinct visual treatment", async () => {
    searchParams = "?driftShow=all";
    mockFetch([ARMED_INPUT, SHADOW_INPUT], [ARMED_EPISODE, SHADOW_EPISODE]);
    await renderPage();

    await waitFor(() => expect(screen.getByTestId("episodes-table")).toBeInTheDocument());
    const rows = screen.getAllByTestId("drift-episode-row");
    expect(rows).toHaveLength(2);

    const armedRow = rows.find((r) => r.getAttribute("data-armed") === "true");
    const shadowRow = rows.find((r) => r.getAttribute("data-armed") === "false");

    // Armed row does NOT have opacity-60
    expect(armedRow?.className).not.toContain("opacity-60");
    // Shadow row DOES have opacity-60
    expect(shadowRow?.className).toContain("opacity-60");
  });

  it("lists ongoing episodes first", async () => {
    searchParams = "?driftShow=all";
    // API order: newest first; the ended episode is newer than the ongoing one.
    const ENDED_NEW = {
      ...SHADOW_EPISODE,
      episode_id: "ep-new",
      first_detected_ts: "2026-11-01T00:00:00Z",
      ongoing: false,
    };
    const ONGOING_OLD = {
      ...ARMED_EPISODE,
      episode_id: "ep-old-ongoing",
      first_detected_ts: "2026-09-01T00:00:00Z",
      ongoing: true,
    };
    mockFetch([ARMED_INPUT, SHADOW_INPUT], [ENDED_NEW, ONGOING_OLD]);
    await renderPage();

    await waitFor(() => expect(screen.getAllByTestId("drift-episode-row")).toHaveLength(2));
    const keys = screen
      .getAllByTestId("drift-episode-row")
      .map((r) => r.getAttribute("data-episode-key"));
    expect(keys[0]).toContain("input-001");
    expect(keys[0]).toContain(String(Date.parse(ONGOING_OLD.first_detected_ts)));
    expect(keys[1]).toContain("input-002");
  });

  it("opens the panel on a row click and writes the episode to the URL", async () => {
    searchParams = "?driftShow=all";
    mockFetch([ARMED_INPUT, SHADOW_INPUT], [ARMED_EPISODE, SHADOW_EPISODE]);
    await renderPage();

    await waitFor(() => expect(screen.getAllByTestId("drift-episode-row")).toHaveLength(2));
    expect(screen.queryByTestId("drift-panel")).toBeNull();
    const row = screen
      .getAllByTestId("drift-episode-row")
      .find((r) => r.getAttribute("data-armed") === "false") as HTMLElement;
    clickRow(row);

    const panel = await screen.findByTestId("drift-panel");
    expect(within(panel).getByRole("heading")).toHaveTextContent("Episode · chan_beta ↓");
    const url = lastUrl();
    expect(url?.get("input_id")).toBe("input-002");
    expect(url?.get("episode")).toBe("2026-10-05T12:00:00Z");
    expect(url?.get("direction")).toBe("-");
    await waitFor(() =>
      expect(
        screen
          .getAllByTestId("drift-episode-row")
          .find((r) => r.getAttribute("data-linked") === "true")
          ?.getAttribute("data-armed"),
      ).toBe("false"),
    );
  });

  it("does not open the panel when a review button in a row is clicked", async () => {
    const fn = mockFetch([ARMED_INPUT], [ARMED_EPISODE]);
    fn.mockImplementation((url: string, init?: RequestInit) =>
      Promise.resolve({
        ok: true,
        json: () =>
          Promise.resolve(
            init?.method === "POST" ? {} : routePayload(url, [ARMED_INPUT], [ARMED_EPISODE]),
          ),
      }),
    );
    await renderPage();

    const row = await screen.findByTestId("drift-episode-row");
    fireEvent.click(within(row).getByTestId("feedback-confirmed"));
    await waitFor(() =>
      expect(fn.mock.calls.some(([, init]) => init?.method === "POST")).toBe(true),
    );
    expect(screen.queryByTestId("drift-panel")).toBeNull();
    expect(onUrlUpdate.mock.calls.some(([e]) => e.searchParams.has("input_id"))).toBe(false);
  });

  it("closes the panel and clears the link keys", async () => {
    searchParams = `?input_id=input-001&episode=${encodeURIComponent(ARMED_EPISODE.first_detected_ts)}&direction=${encodeURIComponent("+")}&driftWeeks=26`;
    mockFetch([ARMED_INPUT], [ARMED_EPISODE]);
    await renderPage();

    const panel = await screen.findByTestId("drift-panel");
    fireEvent.click(within(panel).getByTestId("drift-panel-close"));

    await waitFor(() => expect(screen.queryByTestId("drift-panel")).toBeNull());
    const url = lastUrl();
    expect(url?.has("input_id")).toBe(false);
    expect(url?.has("episode")).toBe(false);
    expect(url?.has("direction")).toBe(false);
    expect(url?.get("driftWeeks")).toBe("26");
    expect(document.querySelector('[data-linked="true"]')).toBeNull();
  });

  it("opens the panel in input mode for an input-only link", async () => {
    searchParams = "?input_id=input-002";
    mockFetch([ARMED_INPUT, SHADOW_INPUT], [ARMED_EPISODE]);
    await renderPage();

    const panel = await screen.findByTestId("drift-panel");
    // The panel opens once the inputs list holds the linked input (ADR-089 D2).
    await waitFor(() =>
      expect(within(panel).getByRole("heading")).toHaveTextContent("Input · chan_beta"),
    );
    expect(within(panel).getByTestId("drift-series-panel")).toBeInTheDocument();
    await waitFor(() =>
      expect(within(panel).getByTestId("drift-input-summary")).toHaveTextContent(
        "Only 8 weeks of history",
      ),
    );
    expect(within(panel).queryByTestId("drift-episode-details")).toBeNull();
    expect(within(panel).queryByTestId("feedback-confirmed")).toBeNull();
    const openRow = screen
      .getAllByTestId("input-health-row")
      .find((r) => r.getAttribute("data-open") === "true");
    expect(openRow?.getAttribute("data-input-id")).toBe("input-002");
    expect(screen.queryByTestId("drift-link-note")).toBeNull();
  });

  it("opens no panel for an input-only link to an unknown input", async () => {
    searchParams = "?input_id=input-404";
    const fn = mockFetch([ARMED_INPUT], []);
    await renderPage();

    await waitFor(() => expect(screen.getAllByTestId("input-health-row")).toHaveLength(1));
    expect(screen.queryByTestId("drift-panel")).toBeNull();
    const paths = fn.mock.calls.map(([url]) => new URL(String(url), "http://x").pathname);
    expect(paths.some((path) => path.includes("/input-404/series"))).toBe(false);
    expect(screen.queryByTestId("drift-link-note")).toBeNull();
  });
});

describe("DriftWatchView — link note for a page-list episode", () => {
  /** The page's lists answer normally; the narrow lookup (episodes with `since`) answers `lookup`. */
  function mockLookupFetch(lookup: { ok: boolean; status: number; body: unknown }) {
    const fn = vi.fn((url: string, _init?: RequestInit) => {
      const u = new URL(String(url), "http://x");
      if (u.pathname.endsWith("/episodes") && u.searchParams.has("since")) {
        return Promise.resolve({
          ok: lookup.ok,
          status: lookup.status,
          json: () => Promise.resolve(lookup.body),
        });
      }
      return Promise.resolve({
        ok: true,
        status: 200,
        json: () => Promise.resolve(routePayload(url, [ARMED_INPUT], [ARMED_EPISODE])),
      });
    });
    vi.stubGlobal("fetch", fn);
    return fn;
  }

  const LOOKUP_KEY = [
    "drift-watch",
    "linked-episode",
    "tenant_1",
    "gh_A",
    ARMED_EPISODE.first_detected_ts,
  ];

  async function openFromRow() {
    await renderPage();
    const row = await screen.findByTestId("drift-episode-row");
    clickRow(row);
    await waitFor(() => expect(lastUrl()?.get("episode")).toBe(ARMED_EPISODE.first_detected_ts));
  }

  it("shows no link note when the open episode comes from the page list and its lookup fails", async () => {
    const fn = mockLookupFetch({ ok: false, status: 500, body: {} });
    await openFromRow();

    await waitFor(() => expect(queryClient.getQueryState(LOOKUP_KEY)?.status).toBe("error"));
    expect(
      fn.mock.calls.some(([url]) => new URL(String(url), "http://x").searchParams.has("since")),
    ).toBe(true);
    expect(screen.getByTestId("drift-panel")).toBeInTheDocument();
    expect(screen.queryByTestId("drift-link-note")).toBeNull();
  });

  it("shows no link note when the open episode comes from the page list and its lookup misses", async () => {
    mockLookupFetch({ ok: true, status: 200, body: [] });
    await openFromRow();

    await waitFor(() => expect(queryClient.getQueryState(LOOKUP_KEY)?.data).toEqual([]));
    expect(screen.getByTestId("drift-panel")).toBeInTheDocument();
    expect(screen.queryByTestId("drift-link-note")).toBeNull();
  });
});

describe("DriftWatchView — empty state", () => {
  it("shows the empty state message when no episodes are returned", async () => {
    mockFetch([ARMED_INPUT], []);
    await renderPage();

    await waitFor(() => {
      expect(screen.getByTestId("episodes-empty-state")).toBeInTheDocument();
    });

    expect(screen.getByTestId("episodes-empty-state")).toHaveTextContent(
      "No drift episodes recorded yet.",
    );
  });
});

describe("DriftWatchView — display formatting", () => {
  it("renders false_alarm_rate as per-month without scaling", async () => {
    mockFetch([{ ...ARMED_INPUT, false_alarm_rate: 0.55 }], []);
    await renderPage();
    await waitFor(() => expect(screen.getByTestId("input-health-row")).toBeInTheDocument());
    expect(screen.getByTestId("input-far")).toHaveTextContent("0.55/mo");
  });

  it("renders a '-' episode magnitude with a minus sign", async () => {
    searchParams = "?driftShow=all";
    mockFetch([], [{ ...SHADOW_EPISODE, direction: "-", offset_estimate: 1.637 }]);
    await renderPage();
    await waitFor(() => {
      expect(screen.getByTestId("episodes-table")).toBeInTheDocument();
    });
    const row = screen.getByTestId("drift-episode-row");
    expect(row).toHaveTextContent("-1.637");
    expect(row).not.toHaveTextContent("+1.637");
  });

  it("renders a '+' episode magnitude with a plus sign", async () => {
    mockFetch([], [{ ...ARMED_EPISODE, direction: "+", offset_estimate: 3.417 }]);
    await renderPage();
    await waitFor(() => {
      expect(screen.getByTestId("episodes-table")).toBeInTheDocument();
    });
    expect(screen.getByTestId("drift-episode-row")).toHaveTextContent("+3.417");
  });

  it("renders direction arrows with accessible aria-labels instead of raw +/-", async () => {
    searchParams = "?driftShow=all";
    mockFetch([], [ARMED_EPISODE, SHADOW_EPISODE]);
    await renderPage();
    await waitFor(() => {
      expect(screen.getByTestId("episodes-table")).toBeInTheDocument();
    });
    const arrows = screen.getAllByTestId("episode-direction-arrow");
    expect(arrows).toHaveLength(2);
    // The '+' episode must render an upward arrow, not the raw '+' character.
    const upArrow = arrows.find((el) => el.getAttribute("aria-label") === "upward");
    expect(upArrow).toBeDefined();
    expect(upArrow?.textContent).toBe("↑");
    // The '-' episode must render a downward arrow.
    const downArrow = arrows.find((el) => el.getAttribute("aria-label") === "downward");
    expect(downArrow).toBeDefined();
    expect(downArrow?.textContent).toBe("↓");
    // Raw "+" and "-" must not appear inside the direction cells.
    for (const arrow of arrows) {
      expect(arrow.textContent).not.toBe("+");
      expect(arrow.textContent).not.toBe("-");
    }
  });
});

describe("DriftWatchView — alert policy display", () => {
  const ALERT_INPUT = {
    ...ARMED_INPUT,
    greenhouse_id: "gh_A",
    oos_count: 2,
    raw_count: 3,
    budget: 3,
    alert_state: "eligible",
    alert_state_reason: "2 episodes in 13 weeks, at or under budget",
  };

  it("shows the out-of-sample figure against budget", async () => {
    mockFetch([ALERT_INPUT], []);
    await renderPage();
    await waitFor(() => expect(screen.getByTestId("input-oos")).toBeInTheDocument());
    expect(screen.getByTestId("input-oos")).toHaveTextContent("2 of 3 in 13 weeks");
    // The false-alarm rate is a calibration figure, not a live one (ADR-089 D7).
    const headers = within(screen.getByTestId("input-health-table"))
      .getAllByRole("columnheader")
      .map((th) => th.textContent);
    expect(headers).toContain("False alarms/mo (calibration)");
  });

  it("shows a dash instead of the out-of-sample text when oos_count is null", async () => {
    mockFetch([{ ...ALERT_INPUT, oos_count: null }], []);
    await renderPage();
    await waitFor(() => expect(screen.getByTestId("input-health-row")).toBeInTheDocument());
    expect(screen.getByTestId("input-oos")).toHaveTextContent("—");
    expect(screen.getByTestId("input-oos")).not.toHaveTextContent("in 13 weeks");
  });

  it("shows the alert_state badge with its reason", async () => {
    mockFetch([ALERT_INPUT], []);
    await renderPage();
    await waitFor(() => expect(screen.getByTestId("input-alert-state")).toBeInTheDocument());
    expect(screen.getByTestId("input-alert-state")).toHaveTextContent("eligible");

    fireEvent.click(screen.getByTestId("input-open"));
    const summary = await screen.findByTestId("drift-input-summary");
    expect(within(summary).getByTestId("input-alert-reason")).toHaveTextContent(
      "2 episodes in 13 weeks, at or under budget",
    );
  });

  it("prefers the signed robust offset over the legacy magnitude", async () => {
    mockFetch(
      [],
      [{ ...ARMED_EPISODE, direction: "+", offset_estimate: 3.417, offset_robust: -2.9 }],
    );
    await renderPage();
    await waitFor(() => expect(screen.getByTestId("episodes-table")).toBeInTheDocument());
    const row = screen.getByTestId("drift-episode-row");
    expect(row).toHaveTextContent("-2.900");
    expect(row).not.toHaveTextContent("3.417");
  });

  it("shows suppressed text, label and alert message", async () => {
    mockFetch(
      [],
      [
        {
          ...ARMED_EPISODE,
          suppressed_by: "stuck_fault",
          label: "false_alarm",
          alert_message: "Two probes disagree. One of the two probes may have drifted.",
        },
      ],
    );
    await renderPage();
    await waitFor(() => expect(screen.getByTestId("episodes-table")).toBeInTheDocument());
    const row = screen.getByTestId("drift-episode-row");
    expect(within(row).getByTestId("episode-suppressed")).toHaveTextContent(
      "suppressed (stuck sensor)",
    );
    expect(within(row).getByTestId("episode-label")).toHaveTextContent("False alarm");
    expect(screen.queryByTestId("episode-message")).toBeNull();

    // The alert message moved from a second table row into the panel's details.
    clickRow(row);
    const panel = await screen.findByTestId("drift-panel");
    expect(within(panel).getByTestId("episode-message")).toHaveTextContent(
      "Two probes disagree. One of the two probes may have drifted.",
    );
  });
});

describe("DriftWatchView — feedback", () => {
  function mockFetchWithPost(post: () => Promise<{ ok: boolean; status?: number }>) {
    const fn = vi.fn((url: string, init?: RequestInit) => {
      if (init?.method === "POST") return post();
      const payload = routePayload(url, [], [ARMED_EPISODE]);
      return Promise.resolve({ ok: true, json: () => Promise.resolve(payload) });
    });
    vi.stubGlobal("fetch", fn);
    return fn;
  }

  it("POSTs the natural key then refetches", async () => {
    const fn = mockFetchWithPost(() => Promise.resolve({ ok: true }));
    await renderPage();
    await waitFor(() => expect(screen.getByTestId("feedback-confirmed")).toBeInTheDocument());
    const getsBefore = fn.mock.calls.filter(([, i]) => i?.method !== "POST").length;

    fireEvent.click(screen.getByTestId("feedback-confirmed"));

    await waitFor(() => {
      const gets = fn.mock.calls.filter(([, i]) => i?.method !== "POST").length;
      expect(gets).toBeGreaterThan(getsBefore);
    });
    const post = fn.mock.calls.find(([, i]) => i?.method === "POST");
    expect(post?.[0]).toBe("/api/bff/drift-watch/feedback");
    expect(JSON.parse(String(post?.[1]?.body))).toEqual({
      tenant_id: "tenant_1",
      greenhouse_id: "gh_A",
      input_id: "input-001",
      direction: "+",
      first_detected_ts: "2026-10-10T08:00:00Z",
      label: "confirmed_drift",
    });
  });

  it("disables both buttons while the request is pending", async () => {
    let resolve: (v: { ok: boolean }) => void = () => {};
    mockFetchWithPost(
      () =>
        new Promise((r) => {
          resolve = r;
        }),
    );
    await renderPage();
    await waitFor(() => expect(screen.getByTestId("feedback-false-alarm")).toBeInTheDocument());

    fireEvent.click(screen.getByTestId("feedback-false-alarm"));

    await waitFor(() => expect(screen.getByTestId("feedback-false-alarm")).toBeDisabled());
    expect(screen.getByTestId("feedback-confirmed")).toBeDisabled();
    resolve({ ok: true });
    await waitFor(() => expect(screen.getByTestId("feedback-false-alarm")).not.toBeDisabled());
  });

  it("shows an error when the POST fails", async () => {
    mockFetchWithPost(() => Promise.resolve({ ok: false, status: 500 }));
    await renderPage();
    await waitFor(() => expect(screen.getByTestId("feedback-confirmed")).toBeInTheDocument());
    fireEvent.click(screen.getByTestId("feedback-confirmed"));
    await waitFor(() => expect(screen.getByTestId("feedback-error")).toBeInTheDocument());
    expect(screen.getByTestId("feedback-error")).toHaveTextContent("500");
    expect(screen.getByTestId("feedback-confirmed")).not.toBeDisabled();
  });
});

// ---------------------------------------------------------------------------
// Deep link (?input_id=&episode=&direction=, built by buildDriftWatchHref)
// ---------------------------------------------------------------------------

describe("DriftWatchView — deep link to an episode", () => {
  /** An episode months before the input's last processed hour (outside 13 weeks). */
  const OLD_EPISODE = {
    ...ARMED_EPISODE,
    episode_id: "ep-old",
    first_detected_ts: "2026-03-01T08:00:00Z",
    last_confirmed_ts: "2026-03-02T08:00:00Z",
  };
  const ANCHOR_END = "2026-10-15T00:00:00Z";

  function seriesPayload(windowStart: string, windowEnd: string) {
    return {
      input_id: "input-001",
      kind: "paired_probes",
      target_channel: "chan_alpha",
      unit: "°C",
      status: "armed",
      alert_state: "off",
      min_shift: 0.3,
      alert_floor: 0.5,
      h: 4,
      window_start: windowStart,
      window_end: windowEnd,
      points: [{ ts: "2026-03-01T09:00:00Z", dev: 0.1, s_pos: 1, s_neg: 0 }],
      episodes: [
        {
          first_detected_ts: OLD_EPISODE.first_detected_ts,
          last_confirmed_ts: OLD_EPISODE.last_confirmed_ts,
          direction: "+",
          label: null,
        },
      ],
      replay_mismatch: 0,
    };
  }

  function mockDeepLinkFetch(episodes: unknown[]) {
    const fetchMock = vi.fn((url: string) => {
      const u = new URL(String(url), "http://x");
      let payload: unknown = episodes;
      if (u.pathname.endsWith("/series")) {
        const start = u.searchParams.get("start");
        const end = u.searchParams.get("end");
        payload =
          start && end
            ? seriesPayload(start, end)
            : seriesPayload("2026-07-16T00:00:00Z", ANCHOR_END);
      } else if (u.pathname.endsWith("/inputs")) {
        payload = [ARMED_INPUT, SHADOW_INPUT];
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(payload) });
    });
    vi.stubGlobal("fetch", fetchMock);
    return fetchMock;
  }

  it("opens the panel on the linked episode with its chart centred and its band and row highlighted", async () => {
    searchParams = `?input_id=input-001&episode=${encodeURIComponent("2026-03-01T08:00:00+00:00")}&direction=${encodeURIComponent("+")}`;
    const fetchMock = mockDeepLinkFetch([ARMED_EPISODE, OLD_EPISODE, SHADOW_EPISODE]);

    render(createElement(DriftWatchView), { wrapper });

    const panel = await screen.findByTestId("drift-panel");
    const band = await within(panel).findByTestId("episode-band");
    expect(band.getAttribute("data-highlighted")).toBe("true");

    // SHADOW_EPISODE has ended: the default 'ongoing' filter hides it (ADR-091 D1).
    await waitFor(() => expect(screen.getAllByTestId("drift-episode-row")).toHaveLength(2));
    const linked = screen
      .getAllByTestId("drift-episode-row")
      .filter((r) => r.getAttribute("data-linked") === "true");
    expect(linked).toHaveLength(1);
    expect(linked[0].getAttribute("data-episode-key")).toContain("|+|");
    expect(linked[0].textContent).toContain("+0.420");

    // The episode is outside the default 13 weeks: the window is centred on it.
    const explicit = fetchMock.mock.calls
      .map(([url]) => new URL(String(url), "http://x"))
      .find((u) => u.pathname.endsWith("/series") && u.searchParams.has("start"));
    expect(explicit).toBeDefined();
    const start = Date.parse(explicit?.searchParams.get("start") ?? "");
    const end = Date.parse(explicit?.searchParams.get("end") ?? "");
    const ep = Date.parse(OLD_EPISODE.first_detected_ts);
    expect(start < ep && ep < end).toBe(true);
    expect(Math.abs((start + end) / 2 - ep)).toBeLessThan(1000);
    expect(screen.queryByTestId("drift-link-note")).toBeNull();
  });

  it("shows a short note and the normal page when the linked episode no longer exists", async () => {
    searchParams = "?input_id=input-001&episode=2025-01-01T00:00:00Z&direction=-";
    mockDeepLinkFetch([ARMED_EPISODE, SHADOW_EPISODE]);

    render(createElement(DriftWatchView), { wrapper });

    const note = await screen.findByTestId("drift-link-note");
    expect(note.textContent).toContain("not found");
    expect(screen.queryByTestId("drift-panel")).toBeNull();
    await waitFor(() => expect(screen.getAllByTestId("input-health-row")).toHaveLength(2));
    // Only the ongoing ARMED_EPISODE shows under the default filter.
    await waitFor(() => expect(screen.getAllByTestId("drift-episode-row")).toHaveLength(1));
    expect(document.querySelector('[data-linked="true"]')).toBeNull();
    expect(screen.queryByTestId("drift-panel")).toBeNull();
  });

  const CLOSED_LINK = `?input_id=input-002&episode=${encodeURIComponent(SHADOW_EPISODE.first_detected_ts)}&direction=${encodeURIComponent("-")}`;

  it("opens a deep link to a closed episode and keeps its row under the default filter", async () => {
    searchParams = CLOSED_LINK;
    mockDeepLinkFetch([ARMED_EPISODE, SHADOW_EPISODE]);

    render(createElement(DriftWatchView), { wrapper });

    expect(await screen.findByTestId("drift-panel")).toBeInTheDocument();
    await waitFor(() => expect(screen.getAllByTestId("drift-episode-row")).toHaveLength(2));
    const linked = screen
      .getAllByTestId("drift-episode-row")
      .filter((r) => r.getAttribute("data-linked") === "true");
    expect(linked).toHaveLength(1);
    expect(linked[0].getAttribute("data-episode-key")).toContain("|-|");
    expect(screen.getByTestId("filter-show-ongoing").getAttribute("aria-pressed")).toBe("true");
    expect(screen.queryByTestId("drift-link-note")).toBeNull();
  });

  it("hides the closed episode row again after the panel closes", async () => {
    searchParams = CLOSED_LINK;
    mockDeepLinkFetch([ARMED_EPISODE, SHADOW_EPISODE]);

    render(createElement(DriftWatchView), { wrapper });

    const panel = await screen.findByTestId("drift-panel");
    await waitFor(() => expect(screen.getAllByTestId("drift-episode-row")).toHaveLength(2));
    fireEvent.click(within(panel).getByTestId("drift-panel-close"));

    await waitFor(() => expect(screen.queryByTestId("drift-panel")).toBeNull());
    await waitFor(() => expect(screen.getAllByTestId("drift-episode-row")).toHaveLength(1));
    expect(document.querySelector('[data-linked="true"]')).toBeNull();
  });
});

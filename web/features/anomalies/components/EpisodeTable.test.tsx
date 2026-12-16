import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { NuqsTestingAdapter } from "nuqs/adapters/testing";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { paginateItems } from "@/components/ui/TablePagination";

import type { AnomalyEpisode } from "@/features/anomalies/api/episodes";
import {
  buildExportRows,
  EpisodeTable,
  EXPORT_HEADERS,
} from "@/features/anomalies/components/EpisodeTable";
import type { AnomalyEpisodesState } from "@/features/anomalies/hooks/useAnomalyEpisodes";

const mocks = vi.hoisted(() => ({ episodes: vi.fn(), exportCsv: vi.fn() }));

vi.mock("@/features/monitoring/hooks/useReadingsBounds", () => ({
  useReadingsBounds: () => ({ minTimestamp: null, maxTimestamp: null }),
}));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("@/features/anomalies/hooks/useAnomalyEpisodes", () => ({
  useAnomalyEpisodes: mocks.episodes,
}));
vi.mock("@/lib/exportCsv", () => ({ exportCsv: mocks.exportCsv }));
// Pass-through spy: records the page index of every render (ADR-087 §7.1 N7).
vi.mock("@/components/ui/TablePagination", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/components/ui/TablePagination")>();
  return { ...original, paginateItems: vi.fn(original.paginateItems) };
});
vi.mock("@/features/anomalies/hooks/useEpisodeExplanation", () => ({
  useEpisodeExplanation: () => ({ data: null, isLoading: true, isError: false, error: null }),
}));

afterEach(cleanup);

const BASE: AnomalyEpisodesState = {
  episodes: [],
  anomalyCount: null,
  driftInfoItems: [],
  isLoading: false,
  isRefetching: false,
  isError: false,
  error: null,
};

function episode(): AnomalyEpisode {
  return {
    episode_id: "humidity:statistical:drop:2026-01-01T00:00:00Z",
    channel: "humidity",
    detector: "statistical",
    direction: "drop",
    start_ts: "2026-01-01T00:00:00Z",
    end_ts: "2026-01-01T00:45:00Z",
    duration_seconds: 2700,
    sample_count: 10,
    peak_score: 0.85,
    peak_ts: "2026-01-01T00:30:00Z",
    severity: "warning",
    first_value: 32,
    last_value: 30,
    peak_value: 29,
    trend: "worsening",
    movement: "falling",
    slope_per_hour: -2.7,
    affected_sensors: ["humidity"],
    headline: "Unexpected humidity drop",
    is_truncated_start: false,
    is_truncated_end: false,
    samples: [],
    frozen_sample_count: null,
    raw_slot_count: null,
  };
}

interface TableInputs {
  readonly windowStart?: string;
  readonly threshold?: number;
}

function renderTable(state: Partial<AnomalyEpisodesState>, search: string, fallback?: ReactNode) {
  mocks.episodes.mockReturnValue({ ...BASE, ...state });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const tree = ({ windowStart = "2026-01-01T00:00:00Z", threshold = 0.5 }: TableInputs = {}) => (
    <NuqsTestingAdapter searchParams={search}>
      <QueryClientProvider client={client}>
        <EpisodeTable
          windowStart={windowStart}
          windowEnd="2026-01-02T00:00:00Z"
          threshold={threshold}
          anomalyCount={null}
          fallback={fallback}
        />
      </QueryClientProvider>
    </NuqsTestingAdapter>
  );
  const result = render(tree());
  return { ...result, rerenderWith: (inputs: TableInputs) => result.rerender(tree(inputs)) };
}

const OPEN = "?explanation=rec-1&tenant=t&gh=g";

describe("EpisodeTable — explanation panel is independent of the list state", () => {
  beforeEach(() => mocks.episodes.mockReset());

  it("opens the panel while the list is loading", () => {
    renderTable({ isLoading: true }, OPEN);
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
  });

  it("opens the panel on error without a fallback", () => {
    renderTable({ isError: true, error: new Error("boom") }, OPEN);
    expect(screen.getByRole("alert")).toBeTruthy();
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
  });

  it("opens the panel on error with a fallback", () => {
    renderTable({ isError: true, error: new Error("boom") }, OPEN, <p>per-sample</p>);
    expect(screen.getByTestId("episode-fallback")).toBeTruthy();
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
  });

  it("opens the panel for an empty list", () => {
    renderTable({}, OPEN);
    expect(screen.getByText("No anomaly episodes in this window.")).toBeTruthy();
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
  });

  it("opens exactly one panel for a loaded list", () => {
    renderTable({ episodes: [episode()] }, OPEN);
    expect(screen.getByTestId("episode-table").className).not.toContain("md:pr-");
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
  });

  it("renders no dialog without the explanation param", () => {
    renderTable({ episodes: [episode()] }, "?tenant=t&gh=g");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("does not shift the empty state when the side panel is open", () => {
    renderTable({}, OPEN);
    expect(screen.getByTestId("episode-empty").className).not.toContain("md:pr-");
  });
});

// Exactly what _site_detector_episode_dict (anomaly_episode_service.py) sends.
function siteEpisode(): AnomalyEpisode {
  return {
    ...episode(),
    episode_id: "rec-site-1",
    record_id: "rec-site-1",
    channel: "air_temperature",
    detector: "pair_air_canopy",
    direction: null,
    start_ts: "2026-01-01T00:00:00Z",
    end_ts: "2026-01-01T06:00:00Z",
    duration_seconds: 21600,
    sample_count: 0,
    peak_score: 0,
    peak_ts: "2026-01-01T00:00:00Z",
    severity: "unclassified",
    first_value: null,
    last_value: null,
    peak_value: null,
    trend: "flat",
    movement: "steady",
    slope_per_hour: null,
    affected_sensors: ["air_temperature", "canopy_temperature"],
    headline: "Sensor check (pair air canopy): air temperature",
    samples: [],
  };
}

function driftEpisode(): AnomalyEpisode {
  return {
    ...siteEpisode(),
    episode_id: "drift_watch:abc",
    record_id: null,
    channel: "temperature",
    detector: "drift_watch",
    severity: "warning",
    affected_sensors: [],
    headline: "Calibration drift",
  };
}

describe("EpisodeTable — site-detector episodes (ADR-046)", () => {
  beforeEach(() => mocks.episodes.mockReset());

  it("renders the detector card for a site-detector episode and no sample list", () => {
    renderTable({ episodes: [siteEpisode()] }, "?tenant=t&gh=g");
    expect(screen.getByTestId("detector-episode-card")).toBeTruthy();
    expect(screen.queryByTestId("drift-alert-card")).toBeNull();
    expect(screen.queryByText(/highest-scoring/)).toBeNull();
  });

  it("renders no detector card for a reading episode", () => {
    renderTable({ episodes: [episode()] }, "?tenant=t&gh=g");
    expect(screen.getByTestId("episode-summary")).toBeTruthy();
    expect(screen.queryByTestId("detector-episode-card")).toBeNull();
  });

  it("renders no detector card for a drift episode", () => {
    renderTable({ episodes: [driftEpisode()] }, "?tenant=t&gh=g");
    expect(screen.getByTestId("drift-alert-card")).toBeTruthy();
    expect(screen.queryByTestId("detector-episode-card")).toBeNull();
  });

  it("exports empty samples and peak_score cells for a site-detector episode", () => {
    const rows = buildExportRows([siteEpisode(), episode()]);
    const samplesAt = EXPORT_HEADERS.indexOf("samples");
    const scoreAt = EXPORT_HEADERS.indexOf("peak_score");
    expect(rows[0][samplesAt]).toBe("");
    expect(rows[0][scoreAt]).toBe("");
    expect(rows[1][samplesAt]).toBe(10);
    expect(rows[1][scoreAt]).toBe(0.85);
    // Every other cell is unchanged.
    expect(rows[0][EXPORT_HEADERS.indexOf("channel")]).toBe("air_temperature");
    expect(rows[0][EXPORT_HEADERS.indexOf("headline")]).toBe(
      "Sensor check (pair air canopy): air temperature",
    );
  });
});

const ELEVEN_HEADERS = [
  "start",
  "end",
  "duration_seconds",
  "channel",
  "direction",
  "samples",
  "peak_score",
  "first_value",
  "peak_value",
  "trend",
  "headline",
];

/**
 * Episode number `n`: unique id, start (n minutes after midnight) and channel
 * `rowNN`, shown in its summary as "RowNN" so the rendered order can be read.
 */
function numbered(n: number, fields: Partial<AnomalyEpisode> = {}): AnomalyEpisode {
  const tag = String(n).padStart(2, "0");
  const start = new Date(Date.UTC(2026, 0, 1, 0, n)).toISOString();
  return {
    ...episode(),
    episode_id: `episode-${tag}`,
    channel: `row${tag}`,
    start_ts: start,
    end_ts: start,
    peak_ts: start,
    ...fields,
  };
}

function list(count: number, fields: (n: number) => Partial<AnomalyEpisode> = () => ({})) {
  return Array.from({ length: count }, (_, n) => numbered(n, fields(n)));
}

/** Row numbers of the shown episode summaries, top to bottom. */
function shownRows(): string[] {
  return screen
    .queryAllByTestId("episode-summary")
    .map((el) => /Row(\d\d)/.exec(el.textContent ?? "")?.[1] ?? "?");
}

function choose(testId: string, value: string) {
  fireEvent.change(screen.getByTestId(testId), { target: { value } });
}

function goToPage2() {
  fireEvent.click(screen.getByRole("button", { name: "Next page" }));
  expect(screen.getByTestId("table-pagination-page").textContent).toContain("Page 2 of");
}

const SCOPE = "?tenant=t&gh=g";

describe("EpisodeTable — sort and filter (ADR-087)", () => {
  beforeEach(() => {
    mocks.episodes.mockReset();
    mocks.exportCsv.mockReset();
  });

  it("shows the toolbar above a loaded list and not in the loading, error, fallback or empty states", () => {
    const states: Partial<AnomalyEpisodesState>[] = [
      { isLoading: true },
      { isError: true, error: new Error("boom") },
      {},
    ];
    for (const state of states) {
      renderTable(state, SCOPE);
      expect(screen.queryByTestId("table-view-bar")).toBeNull();
      cleanup();
    }
    renderTable({ isError: true, error: new Error("boom") }, SCOPE, <p>per-sample</p>);
    expect(screen.getByTestId("episode-fallback")).toBeTruthy();
    expect(screen.queryByTestId("table-view-bar")).toBeNull();
    cleanup();

    renderTable({ episodes: list(2) }, SCOPE);
    const table = screen.getByTestId("episode-table");
    expect(table.firstElementChild).toBe(screen.getByTestId("table-view-bar"));
  });

  it("filters before paginating: a filter on a 15-episode list shows only its 3 matches and no pager", () => {
    renderTable(
      { episodes: list(15, (n) => ({ detector: n < 12 ? "alpha_check" : "beta_check" })) },
      SCOPE,
    );
    expect(shownRows()).toEqual(["00", "01", "02", "03", "04", "05", "06", "07", "08", "09"]);
    expect(screen.getByTestId("table-pagination")).toBeTruthy();

    choose("table-view-filter-detector", "beta_check");
    expect(shownRows()).toEqual(["12", "13", "14"]);
    expect(screen.queryByTestId("table-pagination")).toBeNull();
  });

  it("returns to page 1 when a filter changes", () => {
    renderTable(
      { episodes: list(15, (n) => ({ detector: n < 12 ? "alpha_check" : "beta_check" })) },
      SCOPE,
    );
    goToPage2();
    // 12 matches still span two pages, so only the reset can bring page 1 back.
    choose("table-view-filter-detector", "alpha_check");
    expect(screen.getByTestId("table-pagination-page").textContent).toContain("Page 1 of 2");
    expect(shownRows()[0]).toBe("00");
  });

  it("returns to page 1 when the sort changes", () => {
    renderTable({ episodes: list(15) }, SCOPE);
    goToPage2();
    choose("table-view-sort", "start");
    expect(screen.getByTestId("table-pagination-page").textContent).toContain("Page 1 of 2");
    expect(shownRows()[0]).toBe("14");
  });

  it("sorts the rows by the chosen key and flips with the direction button", () => {
    const durations = [600, 3600, 60, 1800];
    renderTable({ episodes: list(4, (n) => ({ duration_seconds: durations[n] })) }, SCOPE);
    choose("table-view-sort", "duration");
    expect(shownRows()).toEqual(["01", "03", "00", "02"]);
    fireEvent.click(screen.getByTestId("table-view-sort-direction"));
    expect(shownRows()).toEqual(["02", "00", "03", "01"]);
  });

  it("the default order is the order the hook returned", () => {
    const order = [3, 0, 4, 1, 2];
    renderTable({ episodes: order.map((n) => numbered(n)) }, SCOPE);
    expect(shownRows()).toEqual(["03", "00", "04", "01", "02"]);
  });

  it("the verdict filter Not reviewed matches a null verdict and a missing key", () => {
    const withoutKey = numbered(3);
    delete withoutKey.verdict;
    expect("verdict" in withoutKey).toBe(false);
    renderTable(
      {
        episodes: [
          numbered(0, { verdict: "confirmed_anomaly" }),
          numbered(1, { verdict: null }),
          numbered(2, { verdict: "false_positive" }),
          withoutKey,
          numbered(4, { verdict: "unclear" }),
        ],
      },
      SCOPE,
    );
    choose("table-view-filter-verdict", "not_reviewed");
    expect(shownRows()).toEqual(["01", "03"]);
  });

  it("offers a detector the client never listed", () => {
    renderTable({ episodes: [numbered(0), numbered(1, { detector: "zz_new_check" })] }, SCOPE);
    const select = screen.getByTestId("table-view-filter-detector") as HTMLSelectElement;
    const values = Array.from(select.options).map((o) => o.value);
    expect(values).toContain("zz_new_check");
    choose("table-view-filter-detector", "zz_new_check");
    expect(shownRows()).toEqual(["01"]);
  });

  it("shows the filtered-empty state and Clear filters restores the list", () => {
    renderTable({ episodes: list(3) }, SCOPE);
    fireEvent.change(screen.getByTestId("table-view-search"), {
      target: { value: "no episode says this" },
    });
    const empty = screen.getByTestId("episode-filter-empty");
    expect(empty.textContent).toContain("No episodes match the filters.");
    expect(screen.queryAllByTestId("episode-summary")).toHaveLength(0);
    expect(screen.getByTestId("table-view-bar")).toBeTruthy();
    expect(screen.getByText("3 episodes")).toBeTruthy();
    expect(screen.getAllByRole("button", { name: "Clear filters" })).toHaveLength(1);
    expect(screen.queryByTestId("table-view-clear")).toBeNull();

    fireEvent.click(within(empty).getByRole("button", { name: "Clear filters" }));
    expect(screen.queryByTestId("episode-filter-empty")).toBeNull();
    expect(shownRows()).toEqual(["00", "01", "02"]);
  });

  it("keeps the loaded-total count line while filtered", () => {
    renderTable(
      { episodes: list(15, (n) => ({ detector: n < 12 ? "alpha_check" : "beta_check" })) },
      SCOPE,
    );
    choose("table-view-filter-detector", "beta_check");
    expect(screen.getByText("15 episodes")).toBeTruthy();
    expect(screen.getByTestId("table-view-count").textContent).toBe("3 of 15 episodes");
  });

  it("exports the filtered rows in the shown order across all pages", () => {
    // 14 "keep" episodes interleaved with 11 "drop" ones, input not in start order.
    const episodes = list(25, (n) => ({ detector: n % 2 === 0 || n === 23 ? "keep" : "drop" }));
    episodes.reverse();
    [episodes[0], episodes[7]] = [episodes[7], episodes[0]];
    renderTable({ episodes }, SCOPE);
    choose("table-view-filter-detector", "keep");
    choose("table-view-sort", "start");
    expect(screen.getByTestId("table-pagination")).toBeTruthy();

    fireEvent.click(screen.getByTestId("export-episodes-csv"));
    expect(mocks.exportCsv).toHaveBeenCalledTimes(1);
    const { rows } = mocks.exportCsv.mock.calls[0][0] as { rows: unknown[][] };
    expect(rows).toHaveLength(14);
    const starts = rows.map((row) => row[0] as string);
    const expected = episodes
      .filter((e) => e.detector === "keep")
      .map((e) => e.start_ts)
      .sort()
      .reverse();
    expect(starts).toEqual(expected);
  });

  it("the export ends with detector, severity and verdict and keeps the first eleven columns", () => {
    expect(EXPORT_HEADERS.slice(0, 11)).toEqual(ELEVEN_HEADERS);
    expect(EXPORT_HEADERS.slice(11)).toEqual(["detector", "severity", "verdict"]);
    expect(EXPORT_HEADERS).toHaveLength(14);

    const reviewed = numbered(0, {
      detector: "range_check",
      severity: "critical",
      verdict: "unclear",
    });
    const unreviewed = numbered(1);
    delete unreviewed.verdict;
    const [first, second] = buildExportRows([reviewed, unreviewed]);
    expect(first.slice(-3)).toEqual(["range_check", "critical", "unclear"]);
    expect(second.slice(-3)).toEqual(["statistical", "warning", ""]);
    expect(first.slice(0, 4)).toEqual([reviewed.start_ts, reviewed.end_ts, 2700, "row00"]);
    expect(first[10]).toBe("Unexpected humidity drop");
  });

  it("keeps the explanation panel open while a filter empties the list", () => {
    renderTable({ episodes: list(3) }, OPEN);
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
    fireEvent.change(screen.getByTestId("table-view-search"), {
      target: { value: "no episode says this" },
    });
    expect(screen.getByTestId("episode-filter-empty")).toBeTruthy();
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
  });

  it("shows the toolbar clear button while a filter still matches rows", () => {
    renderTable(
      { episodes: list(5, (n) => ({ detector: n < 2 ? "alpha_check" : "beta_check" })) },
      SCOPE,
    );
    expect(screen.queryByTestId("table-view-clear")).toBeNull();
    choose("table-view-filter-detector", "alpha_check");
    expect(shownRows()).toEqual(["00", "01"]);
    expect(screen.getByTestId("table-view-clear")).toBeTruthy();
    expect(screen.getAllByRole("button", { name: "Clear filters" })).toHaveLength(1);
  });

  it("the filtered-empty state shows the refetch cue", () => {
    renderTable({ episodes: list(3), isRefetching: true }, SCOPE);
    fireEvent.change(screen.getByTestId("table-view-search"), {
      target: { value: "no episode says this" },
    });
    expect(screen.getByTestId("episode-filter-empty").closest('[aria-busy="true"]')).not.toBeNull();
  });

  it("never renders the old page after a filter change", () => {
    const spy = vi.mocked(paginateItems);
    renderTable(
      { episodes: list(15, (n) => ({ detector: n < 12 ? "alpha_check" : "beta_check" })) },
      SCOPE,
    );
    goToPage2();
    spy.mockClear();
    // 12 matches still span two pages, so page index 1 would be a valid old page.
    choose("table-view-filter-detector", "alpha_check");
    expect(screen.getByTestId("table-pagination-page").textContent).toContain("Page 1 of 2");
    expect(spy.mock.calls.length).toBeGreaterThan(0);
    expect(spy.mock.calls.map((call) => call[1])).toEqual(spy.mock.calls.map(() => 0));
  });

  it("returns to page 1 when the window or the threshold changes", () => {
    const { rerenderWith } = renderTable({ episodes: list(15) }, SCOPE);
    goToPage2();
    rerenderWith({ windowStart: "2026-01-01T06:00:00Z" });
    expect(screen.getByTestId("table-pagination-page").textContent).toContain("Page 1 of 2");
    expect(shownRows()[0]).toBe("00");

    goToPage2();
    rerenderWith({ windowStart: "2026-01-01T06:00:00Z", threshold: 0.7 });
    expect(screen.getByTestId("table-pagination-page").textContent).toContain("Page 1 of 2");
    expect(shownRows()[0]).toBe("00");
  });
});

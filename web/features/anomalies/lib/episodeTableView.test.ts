import { describe, expect, it } from "vitest";

import {
  applyTableView,
  EMPTY_TABLE_VIEW,
  filterOptions,
  type TableFilterDef,
  type TableViewState,
} from "@/components/ui/tableView";
import type { AnomalyEpisode } from "@/features/anomalies/api/episodes";
import { EPISODE_TABLE_VIEW } from "@/features/anomalies/lib/episodeTableView";

function episode(overrides: Partial<AnomalyEpisode> = {}): AnomalyEpisode {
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
    verdict: null,
    ...overrides,
  };
}

function filterDef(key: string): TableFilterDef<AnomalyEpisode> {
  const def = EPISODE_TABLE_VIEW.filters.find((d) => d.key === key);
  if (!def) throw new Error(`no filter ${key}`);
  return def;
}

function sorted(rows: readonly AnomalyEpisode[], key: string, direction: "asc" | "desc"): string[] {
  const state: TableViewState = { ...EMPTY_TABLE_VIEW, sort: { key, direction } };
  return applyTableView(rows, state, EPISODE_TABLE_VIEW).map((e) => e.episode_id);
}

function filtered(rows: readonly AnomalyEpisode[], key: string, value: string): string[] {
  const state: TableViewState = { ...EMPTY_TABLE_VIEW, filters: { [key]: value } };
  return applyTableView(rows, state, EPISODE_TABLE_VIEW).map((e) => e.episode_id);
}

function searched(rows: readonly AnomalyEpisode[], search: string): string[] {
  const state: TableViewState = { ...EMPTY_TABLE_VIEW, search };
  return applyTableView(rows, state, EPISODE_TABLE_VIEW).map((e) => e.episode_id);
}

describe("EPISODE_TABLE_VIEW filters", () => {
  it("derives the detector options from the episodes, including an id nobody listed", () => {
    const rows = [episode({ episode_id: "a", detector: "zz_new_check" })];
    expect(filterOptions(rows, filterDef("detector"))).toEqual([
      { value: "zz_new_check", label: "zz new check", count: 1 },
    ]);
  });

  it("derives the channel options from the episodes, including a name nobody listed", () => {
    const rows = [episode({ episode_id: "a", channel: "qq_probe_9" })];
    expect(filterOptions(rows, filterDef("channel"))).toEqual([
      { value: "qq_probe_9", label: "Qq probe 9", count: 1 },
    ]);
  });

  it("offers no detector or channel that is absent from the episodes", () => {
    const rows = [
      episode({ episode_id: "a", detector: "alpha_check", channel: "probe_a" }),
      episode({ episode_id: "b", detector: "alpha_check", channel: "probe_b" }),
    ];
    expect(filterOptions(rows, filterDef("detector")).map((o) => o.value)).toEqual(["alpha_check"]);
    expect(filterOptions(rows, filterDef("channel")).map((o) => o.value)).toEqual([
      "probe_a",
      "probe_b",
    ]);
    expect(filterOptions([], filterDef("detector"))).toEqual([]);
    expect(filterOptions([], filterDef("channel"))).toEqual([]);
  });

  it("always offers the four verdicts in order, with zero counts", () => {
    expect(filterOptions([], filterDef("verdict"))).toEqual([
      { value: "real", label: "Real", count: 0 },
      { value: "false", label: "False", count: 0 },
      { value: "unclear", label: "Unclear", count: 0 },
      { value: "not_reviewed", label: "Not reviewed", count: 0 },
    ]);
  });

  it("counts a null verdict and a missing verdict key as not reviewed", () => {
    const missing = episode({ episode_id: "missing" });
    delete missing.verdict;
    expect("verdict" in missing).toBe(false);
    const rows = [episode({ episode_id: "null", verdict: null }), missing];
    const counts = Object.fromEntries(
      filterOptions(rows, filterDef("verdict")).map((o) => [o.value, o.count]),
    );
    expect(counts).toEqual({ real: 0, false: 0, unclear: 0, not_reviewed: 2 });
    expect(filtered(rows, "verdict", "not_reviewed")).toEqual(["null", "missing"]);
  });

  it("filters by verdict real, false and unclear", () => {
    const rows = [
      episode({ episode_id: "r", verdict: "confirmed_anomaly" }),
      episode({ episode_id: "f", verdict: "false_positive" }),
      episode({ episode_id: "u", verdict: "unclear" }),
      episode({ episode_id: "n", verdict: null }),
    ];
    expect(filtered(rows, "verdict", "real")).toEqual(["r"]);
    expect(filtered(rows, "verdict", "false")).toEqual(["f"]);
    expect(filtered(rows, "verdict", "unclear")).toEqual(["u"]);
  });

  it("orders the severity options most severe first and unknown strings last", () => {
    const rows = ["zeta_level", "warning", "alpha_level", "urgent", "normal", "critical"].map(
      (severity, i) => episode({ episode_id: `e${i}`, severity }),
    );
    const options = filterOptions(rows, filterDef("severity"));
    expect(options.map((o) => o.value)).toEqual([
      "urgent",
      "critical",
      "warning",
      "normal",
      "alpha_level",
      "zeta_level",
    ]);
    expect(options[0]?.label).toBe("Urgent");
  });
});

describe("EPISODE_TABLE_VIEW sort", () => {
  it("sorts by start time newest first and oldest first", () => {
    const rows = [
      episode({ episode_id: "mid", start_ts: "2026-01-02T00:00:00Z" }),
      episode({ episode_id: "old", start_ts: "2026-01-01T00:00:00Z" }),
      episode({ episode_id: "new", start_ts: "2026-01-03T00:00:00Z" }),
    ];
    expect(sorted(rows, "start", "desc")).toEqual(["new", "mid", "old"]);
    expect(sorted(rows, "start", "asc")).toEqual(["old", "mid", "new"]);
  });

  it("sorts by duration with unknown duration last in both directions", () => {
    const rows = [
      episode({ episode_id: "unknown", duration_seconds: null }),
      episode({ episode_id: "short", duration_seconds: 60 }),
      episode({ episode_id: "long", duration_seconds: 3600 }),
    ];
    expect(sorted(rows, "duration", "desc")).toEqual(["long", "short", "unknown"]);
    expect(sorted(rows, "duration", "asc")).toEqual(["short", "long", "unknown"]);
  });

  it("sorts by peak score and puts record-backed episodes last in both directions", () => {
    const rows = [
      episode({ episode_id: "record", sample_count: 0, samples: [], peak_score: 0 }),
      episode({ episode_id: "low", peak_score: 0.2 }),
      episode({ episode_id: "high", peak_score: 0.9 }),
    ];
    expect(sorted(rows, "peak", "desc")).toEqual(["high", "low", "record"]);
    expect(sorted(rows, "peak", "asc")).toEqual(["low", "high", "record"]);
  });

  it("sorts by severity most severe first with an unknown severity last", () => {
    const rows = [
      episode({ episode_id: "unknown", severity: "mystery_level" }),
      episode({ episode_id: "warning", severity: "warning" }),
      episode({ episode_id: "urgent", severity: "urgent" }),
      episode({ episode_id: "normal", severity: "normal" }),
    ];
    expect(sorted(rows, "severity", "desc")).toEqual(["urgent", "warning", "normal", "unknown"]);
    expect(sorted(rows, "severity", "asc")).toEqual(["normal", "warning", "urgent", "unknown"]);
  });

  it("sorts by detector and by channel alphabetically", () => {
    const rows = [
      episode({ episode_id: "1", detector: "mango", channel: "kiwi" }),
      episode({ episode_id: "2", detector: "apple", channel: "zucchini" }),
      episode({ episode_id: "3", detector: "zebra", channel: "beet" }),
    ];
    expect(sorted(rows, "detector", "asc")).toEqual(["2", "1", "3"]);
    expect(sorted(rows, "channel", "asc")).toEqual(["3", "1", "2"]);
    expect(sorted(rows, "detector", "desc")).toEqual(["3", "1", "2"]);
  });

  it("keeps the server order without a sort", () => {
    const rows = [
      episode({ episode_id: "b", start_ts: "2026-01-01T00:00:00Z", peak_score: 0.1 }),
      episode({ episode_id: "c", start_ts: "2026-01-03T00:00:00Z", peak_score: 0.9 }),
      episode({ episode_id: "a", start_ts: "2026-01-02T00:00:00Z", peak_score: 0.5 }),
    ];
    expect(
      applyTableView(rows, EMPTY_TABLE_VIEW, EPISODE_TABLE_VIEW).map((e) => e.episode_id),
    ).toEqual(["b", "c", "a"]);
  });
});

describe("EPISODE_TABLE_VIEW search", () => {
  const target = episode({
    episode_id: "target",
    headline: "Nightly plateau observed",
    channel: "qq_probe",
    detector: "zz_check",
    likely_cause_label: "Vent jammed open",
  });
  const other = episode({
    episode_id: "other",
    headline: "Something else",
    likely_cause_label: null,
  });
  const rows = [other, target];

  it("searches the headline, the channel label, the detector label and the likely cause", () => {
    expect(searched(rows, "plateau")).toEqual(["target"]);
    expect(searched(rows, "Qq probe")).toEqual(["target"]);
    expect(searched(rows, "zz check")).toEqual(["target"]);
    expect(searched(rows, "jammed")).toEqual(["target"]);
  });

  it("the search does not read other fields", () => {
    const row = episode({ episode_id: "uniqueidterm", trend: "easing", headline: "Plain" });
    expect(searched([row], "plain")).toEqual(["uniqueidterm"]);
    expect(searched([row], "uniqueidterm")).toEqual([]);
    expect(searched([row], "easing")).toEqual([]);
  });
});

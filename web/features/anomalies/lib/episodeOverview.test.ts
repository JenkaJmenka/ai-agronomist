import { describe, expect, it } from "vitest";

import {
  detectorColorVars,
  detectorLabel,
  detectorWeekMatrix,
  episodesPerDay,
  hoursPerDay,
  isoWeekStart,
  type OverviewSpan,
  shadeLevel,
  spansOfDay,
  utcDaysOfWindow,
  verdictCounts,
} from "@/features/anomalies/lib/episodeOverview";

function span(
  detector: string,
  start_ts: string,
  end_ts: string,
  verdict: OverviewSpan["verdict"] = null,
): OverviewSpan {
  return { detector, start_ts, end_ts, verdict };
}

describe("utcDaysOfWindow", () => {
  it("lists every UTC day, inclusive of both ends, including days without episodes", () => {
    expect(utcDaysOfWindow("2026-06-01T10:00:00Z", "2026-06-04T03:00:00Z")).toEqual([
      "2026-06-01",
      "2026-06-02",
      "2026-06-03",
      "2026-06-04",
    ]);
  });

  it("uses the UTC day of an offset timestamp", () => {
    // 2026-06-01T23:30:00-02:00 is 2026-06-02T01:30Z.
    expect(utcDaysOfWindow("2026-06-01T23:30:00-02:00", "2026-06-02T05:00:00Z")).toEqual([
      "2026-06-02",
    ]);
  });
});

describe("episodesPerDay", () => {
  const days = utcDaysOfWindow("2026-06-01T00:00:00Z", "2026-06-03T23:59:59Z");

  it("counts each span on the UTC day of its start, not its end", () => {
    const result = episodesPerDay(
      [span("det_a", "2026-06-01T22:00:00Z", "2026-06-03T02:00:00Z")],
      days,
    );
    expect(result.map((d) => d.total)).toEqual([1, 0, 0]);
    expect(result[0]?.byDetector).toEqual({ det_a: 1 });
  });

  it("stacks by detector and the sum of all days equals the number of spans", () => {
    const spans = [
      span("det_a", "2026-06-01T01:00:00Z", "2026-06-01T02:00:00Z"),
      span("det_b", "2026-06-01T05:00:00Z", "2026-06-02T05:00:00Z"),
      span("det_a", "2026-06-02T23:00:00Z", "2026-06-03T01:00:00Z"),
      span("det_a", "2026-06-03T12:00:00Z", "2026-06-03T12:00:00Z"),
      // Started before the window: counted on the first day, so the sum holds.
      span("det_c", "2026-05-31T20:00:00Z", "2026-06-01T03:00:00Z"),
    ];
    const result = episodesPerDay(spans, days);
    expect(result.map((d) => d.day)).toEqual(days);
    expect(result.map((d) => d.total)).toEqual([3, 1, 1]);
    expect(result[0]?.byDetector).toEqual({ det_a: 1, det_b: 1, det_c: 1 });
    expect(result[1]?.byDetector).toEqual({ det_a: 1 });
    expect(result.reduce((sum, d) => sum + d.total, 0)).toBe(spans.length);
  });
});

describe("hoursPerDay", () => {
  it("gives a 22:00 to 02:00 UTC span 2 h on each of the two days", () => {
    const days = ["2026-06-01", "2026-06-02"];
    const result = hoursPerDay(
      [span("det_a", "2026-06-01T22:00:00Z", "2026-06-02T02:00:00Z")],
      days,
      "2026-06-01T00:00:00Z",
      "2026-06-02T23:59:59Z",
    );
    expect(result).toEqual([
      { day: "2026-06-01", hours: 2, episodes: 1 },
      { day: "2026-06-02", hours: 2, episodes: 1 },
    ]);
  });

  it("clips a span to the window", () => {
    const days = ["2026-06-01", "2026-06-02"];
    const result = hoursPerDay(
      [span("det_a", "2026-05-31T12:00:00Z", "2026-06-02T18:00:00Z")],
      days,
      "2026-06-01T06:00:00Z",
      "2026-06-02T10:00:00Z",
    );
    expect(result.map((d) => d.hours)).toEqual([18, 10]);
  });

  it("counts a zero-length span as an episode with 0 hours on its day only", () => {
    const days = ["2026-06-01", "2026-06-02"];
    const result = hoursPerDay(
      [span("det_a", "2026-06-02T08:00:00Z", "2026-06-02T08:00:00Z")],
      days,
      "2026-06-01T00:00:00Z",
      "2026-06-02T23:59:59Z",
    );
    expect(result).toEqual([
      { day: "2026-06-01", hours: 0, episodes: 0 },
      { day: "2026-06-02", hours: 0, episodes: 1 },
    ]);
  });
});

describe("shadeLevel", () => {
  it("is 0 for no value and no episode", () => {
    expect(shadeLevel(0, 10, 0)).toBe(0);
    expect(shadeLevel(0, 10)).toBe(0);
  });

  it("gives a day with a zero-length span (episodes, 0 hours) shade 1", () => {
    const [day] = hoursPerDay(
      [span("det_a", "2026-06-01T08:00:00Z", "2026-06-01T08:00:00Z")],
      ["2026-06-01"],
      "2026-06-01T00:00:00Z",
      "2026-06-01T23:59:59Z",
    );
    expect(day).toBeDefined();
    expect(shadeLevel(day?.hours ?? -1, 10, day?.episodes ?? 0)).toBe(1);
  });

  it("maps max, half and a quarter of max to 4, 2 and 1", () => {
    expect(shadeLevel(8, 8)).toBe(4);
    expect(shadeLevel(4, 8)).toBe(2);
    expect(shadeLevel(2, 8)).toBe(1);
    expect(shadeLevel(2.1, 8)).toBe(2);
    expect(shadeLevel(6, 8)).toBe(3);
  });

  it("clamps a value above max to 4", () => {
    expect(shadeLevel(20, 8)).toBe(4);
  });
});

describe("isoWeekStart", () => {
  it("maps a Sunday to the previous Monday", () => {
    // 2026-06-07 is a Sunday.
    expect(isoWeekStart("2026-06-07T23:00:00Z")).toBe("2026-06-01");
  });

  it("maps a Monday to itself and a Saturday to that week's Monday", () => {
    expect(isoWeekStart("2026-06-01T00:00:00Z")).toBe("2026-06-01");
    expect(isoWeekStart("2026-06-06T12:00:00Z")).toBe("2026-06-01");
    expect(isoWeekStart("2026-06-08T00:00:00Z")).toBe("2026-06-08");
  });
});

describe("detectorWeekMatrix", () => {
  it("lists the weeks of the window and counts by the week of start_ts", () => {
    const matrix = detectorWeekMatrix(
      [
        // Starts on Sunday 2026-06-07, ends in the next week: counts in week 2026-06-01.
        span("det_a", "2026-06-07T22:00:00Z", "2026-06-08T03:00:00Z"),
        span("det_a", "2026-06-09T10:00:00Z", "2026-06-09T11:00:00Z"),
      ],
      "2026-06-03T00:00:00Z",
      "2026-06-16T00:00:00Z",
    );
    expect(matrix.weeks).toEqual(["2026-06-01", "2026-06-08", "2026-06-15"]);
    expect(matrix.rows).toEqual([{ detector: "det_a", total: 2, counts: [1, 1, 0] }]);
  });

  it("sorts rows by total descending, then by name", () => {
    const matrix = detectorWeekMatrix(
      [
        span("zeta", "2026-06-02T00:00:00Z", "2026-06-02T01:00:00Z"),
        span("beta", "2026-06-02T00:00:00Z", "2026-06-02T01:00:00Z"),
        span("alpha", "2026-06-02T00:00:00Z", "2026-06-02T01:00:00Z"),
        span("mid", "2026-06-02T00:00:00Z", "2026-06-02T01:00:00Z"),
        span("mid", "2026-06-03T00:00:00Z", "2026-06-03T01:00:00Z"),
        span("zeta", "2026-06-04T00:00:00Z", "2026-06-04T01:00:00Z"),
        span("zeta", "2026-06-05T00:00:00Z", "2026-06-05T01:00:00Z"),
      ],
      "2026-06-01T00:00:00Z",
      "2026-06-07T00:00:00Z",
    );
    expect(matrix.rows.map((r) => [r.detector, r.total])).toEqual([
      ["zeta", 3],
      ["mid", 2],
      ["alpha", 1],
      ["beta", 1],
    ]);
  });
});

describe("verdictCounts", () => {
  it("maps the three verdicts and null, and the four add up to the number of spans", () => {
    const spans = [
      span("d", "2026-06-01T00:00:00Z", "2026-06-01T01:00:00Z", "confirmed_anomaly"),
      span("d", "2026-06-01T00:00:00Z", "2026-06-01T01:00:00Z", "confirmed_anomaly"),
      span("d", "2026-06-01T00:00:00Z", "2026-06-01T01:00:00Z", "false_positive"),
      span("d", "2026-06-01T00:00:00Z", "2026-06-01T01:00:00Z", "unclear"),
      span("d", "2026-06-01T00:00:00Z", "2026-06-01T01:00:00Z", "unclear"),
      span("d", "2026-06-01T00:00:00Z", "2026-06-01T01:00:00Z", "unclear"),
      span("d", "2026-06-01T00:00:00Z", "2026-06-01T01:00:00Z", null),
      span("d", "2026-06-01T00:00:00Z", "2026-06-01T01:00:00Z", null),
      span("d", "2026-06-01T00:00:00Z", "2026-06-01T01:00:00Z", null),
      span("d", "2026-06-01T00:00:00Z", "2026-06-01T01:00:00Z", null),
    ];
    const counts = verdictCounts(spans);
    expect(counts).toEqual({ real: 2, false: 1, unclear: 3, notReviewed: 4 });
    expect(counts.real + counts.false + counts.unclear + counts.notReviewed).toBe(spans.length);
  });
});

describe("spansOfDay", () => {
  it("returns spans overlapping the day, including one started the day before, sorted by start", () => {
    const late = span("det_b", "2026-06-02T15:00:00Z", "2026-06-02T16:00:00Z");
    const carried = span("det_a", "2026-06-01T22:00:00Z", "2026-06-02T02:00:00Z");
    const before = span("det_c", "2026-06-01T10:00:00Z", "2026-06-01T11:00:00Z");
    const endsAtMidnight = span("det_d", "2026-06-01T20:00:00Z", "2026-06-02T00:00:00Z");
    const after = span("det_e", "2026-06-03T00:00:00Z", "2026-06-03T01:00:00Z");
    expect(spansOfDay([late, before, after, carried, endsAtMidnight], "2026-06-02")).toEqual([
      carried,
      late,
    ]);
  });
});

describe("detectorLabel", () => {
  it("shows underscores as spaces", () => {
    expect(detectorLabel("some_rule_x")).toBe("some rule x");
  });
});

describe("detectorColorVars", () => {
  it("assigns colours by sorted name, not by order of appearance", () => {
    expect(detectorColorVars(["c", "a", "b", "a"])).toEqual({
      a: "var(--chart-1)",
      b: "var(--chart-2)",
      c: "var(--chart-3)",
    });
  });

  it("wraps after 8 colours", () => {
    const names = ["d01", "d02", "d03", "d04", "d05", "d06", "d07", "d08", "d09", "d10"];
    const colours = detectorColorVars([...names].reverse());
    expect(colours.d08).toBe("var(--chart-8)");
    expect(colours.d09).toBe("var(--chart-1)");
    expect(colours.d10).toBe("var(--chart-2)");
  });
});

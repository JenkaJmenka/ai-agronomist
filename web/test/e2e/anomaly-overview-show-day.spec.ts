import { expect, type Route, test } from "@playwright/test";

/** ADR-093 regression (Eugene, 2026-12-16): after "Show this day" the
 *  Episodes overview must keep every day of the period, with the day still
 *  selected. Only the lists below narrow. All BFF routes mocked; the readings
 *  and spans mocks answer from the request window inclusive of both ends, as
 *  production does (/readings/window keeps rows with start <= t <= end). */

const PERIOD_FROM = "2026-12-01T00:00:00.000Z";
const PERIOD_TO = "2026-12-06T00:00:00.000Z";
const DAYS = ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-05"];
const SHOWN_DAY = "2026-12-03";
const HOUR_MS = 3_600_000;
/** The data range: the bounds mock declares it, the readings mock clips to it. */
const DATA_MIN = "2026-12-01T00:00:00+00:00";
const DATA_MAX = "2026-12-05T23:00:00+00:00";

function toApiTs(ms: number): string {
  return new Date(ms).toISOString().replace(".000Z", "+00:00");
}

function windowOf(route: Route): { start: number; end: number } {
  const url = new URL(route.request().url());
  return {
    start: Date.parse(url.searchParams.get("start") ?? ""),
    end: Date.parse(url.searchParams.get("end") ?? ""),
  };
}

/** Hourly rows inside [start, end] (inclusive, as the API), clipped to the
 *  data range — the envelope narrows with the request. */
function readingsOf(start: number, end: number) {
  const rows: { timestamp: string; sensor_a: number; anomaly_score: number | null }[] = [];
  const first = Math.max(Math.ceil(start / HOUR_MS) * HOUR_MS, Date.parse(DATA_MIN));
  const last = Math.min(end, Date.parse(DATA_MAX));
  for (let t = first; t <= last; t += HOUR_MS) {
    rows.push({ timestamp: toApiTs(t), sensor_a: 20 + ((t / HOUR_MS) % 5), anomaly_score: null });
  }
  return { rows, count: rows.length };
}

/** At least one span on every day of the period, neutral detector names. */
const SPANS = DAYS.flatMap((day, i) => [
  {
    episode_id: `ep-${day}-a`,
    record_id: null,
    channel: "sensor_a",
    detector: "alpha_one",
    start_ts: `${day}T0${i + 1}:00:00+00:00`,
    end_ts: `${day}T0${i + 2}:00:00+00:00`,
    verdict: null,
  },
  {
    episode_id: `ep-${day}-b`,
    record_id: null,
    channel: "sensor_b",
    detector: "beta_two",
    start_ts: `${day}T12:00:00+00:00`,
    end_ts: `${day}T13:30:00+00:00`,
    verdict: i % 2 === 0 ? "confirmed_anomaly" : null,
  },
]);

test.beforeEach(async ({ page }) => {
  await page.route("**/api/bff/readings/bounds**", (route) =>
    route.fulfill({
      json: {
        min_timestamp: DATA_MIN,
        max_timestamp: DATA_MAX,
      },
    }),
  );
  await page.route("**/api/bff/readings/window**", (route) => {
    const { start, end } = windowOf(route);
    return route.fulfill({ json: readingsOf(start, end) });
  });
  await page.route("**/api/bff/anomalies/enriched**", (route) =>
    route.fulfill({ json: { rows: [], count: 0, anomaly_count: 0 } }),
  );
  await page.route("**/api/bff/readings/anomalies-in-window**", (route) =>
    route.fulfill({ json: { rows: [], anomaly_count: 0, total_count: 0 } }),
  );
  await page.route("**/api/bff/anomalies/episodes**", (route) =>
    route.fulfill({
      json: { episodes: [], episode_count: 0, anomaly_count: 0, threshold: 0.5 },
    }),
  );
  // Registered after the generic episodes route: the last registered wins.
  await page.route("**/api/bff/anomalies/episodes/spans**", (route) => {
    const { start, end } = windowOf(route);
    const spans = SPANS.filter((s) => {
      const t = Date.parse(s.start_ts);
      return t >= start && t <= end;
    });
    return route.fulfill({
      json: { spans, span_count: spans.length, truncated: false, threshold: 0.5 },
    });
  });
});

test("keeps every day of the period in view A after Show this day", async ({ page }) => {
  await page.goto(`/anomalies?from=${PERIOD_FROM}&to=${PERIOD_TO}`);

  const chart = page.getByTestId("episodes-per-day-chart");
  await expect(chart).toBeVisible();
  for (const day of DAYS) {
    await expect(page.getByTestId(`episodes-day-${day}`)).toBeVisible();
  }

  await page.getByTestId(`episodes-day-${SHOWN_DAY}`).click();
  await expect(page.getByTestId("episode-day-list")).toBeVisible();

  const dayReadings = page.waitForResponse((res) => {
    const url = new URL(res.url());
    return (
      url.pathname.endsWith("/api/bff/readings/window") &&
      url.searchParams.get("start") === `${SHOWN_DAY}T00:00:00.000Z`
    );
  });
  await page.getByTestId("episode-show-day").click();

  await expect
    .poll(() => {
      const params = new URL(page.url()).searchParams;
      return [params.get("from"), params.get("to")];
    })
    .toEqual([`${SHOWN_DAY}T00:00:00.000Z`, "2026-12-04T00:00:00.000Z"]);
  await dayReadings;
  // The page window is now the day, both ends inclusive: 25 hourly readings.
  await expect(page.getByTestId("anomaly-count-summary")).toContainText(" 25 points");

  // The overview keeps the whole period.
  await expect(page.getByTestId("episodes-per-day-columns").getByRole("button")).toHaveCount(
    DAYS.length,
  );
  for (const day of DAYS) {
    await expect(page.getByTestId(`episodes-day-${day}`)).toBeVisible();
  }
  await expect(page.getByTestId(`episodes-day-${SHOWN_DAY}`)).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await expect(page.getByTestId("episode-day-list")).toBeVisible();
  await expect(page.getByTestId("episode-overview-loading")).toHaveCount(0);
  await expect(page.getByTestId("episode-overview-empty")).toHaveCount(0);
});

test("Show whole period restores the period and removes the pin", async ({ page }) => {
  await page.goto(`/anomalies?from=${PERIOD_FROM}&to=${PERIOD_TO}`);
  await page.getByTestId(`episodes-day-${SHOWN_DAY}`).click();
  await page.getByTestId("episode-show-day").click();
  await expect(page.getByTestId("anomaly-count-summary")).toContainText(" 25 points");

  await page.getByTestId("episode-show-period").click();
  await expect
    .poll(() => {
      const params = new URL(page.url()).searchParams;
      return [params.has("overviewFrom"), params.has("overviewTo"), params.get("from")];
    })
    .toEqual([false, false, PERIOD_FROM]);
  await expect(page.getByTestId("anomaly-count-summary")).toContainText(" 120 points");
  await expect(page.getByTestId("episodes-per-day-columns").getByRole("button")).toHaveCount(
    DAYS.length,
  );
  await expect(page.getByTestId("episode-day-list")).toHaveCount(0);
});

test("a reload of a stale pin (two-day range) drops the overview params", async ({ page }) => {
  await page.goto(
    `/anomalies?from=2026-12-02T00:00:00.000Z&to=2026-12-04T00:00:00.000Z` +
      `&overviewFrom=${encodeURIComponent("2026-12-01T00:00:00+00:00")}` +
      `&overviewTo=${encodeURIComponent("2026-12-05T23:00:00+00:00")}`,
  );
  await expect
    .poll(() => {
      const params = new URL(page.url()).searchParams;
      return [params.has("overviewFrom"), params.has("overviewTo")];
    })
    .toEqual([false, false]);
  await expect(page.getByTestId("episodes-per-day-columns").getByRole("button")).toHaveCount(3);
});

test("a period change in Table view drops the pin params (ADR-093 D3)", async ({ page }) => {
  await page.goto(`/anomalies?from=${PERIOD_FROM}&to=${PERIOD_TO}`);
  await page.getByTestId(`episodes-day-${SHOWN_DAY}`).click();
  await page.getByTestId("episode-show-day").click();
  await expect
    .poll(() => {
      const params = new URL(page.url()).searchParams;
      return [params.has("overviewFrom"), params.has("overviewTo"), params.get("from")];
    })
    .toEqual([true, true, `${SHOWN_DAY}T00:00:00.000Z`]);

  const tableTab = page.getByRole("tab", { name: "Table view" });
  await tableTab.click();
  await expect(tableTab).toHaveAttribute("aria-selected", "true");
  await expect(page.getByTestId("episodes-per-day-chart")).toHaveCount(0);

  // Seven days ending at the data end: not one UTC day, so the pin is stale.
  await page.getByTestId("period-select").selectOption("7d");
  await expect
    .poll(() => {
      const params = new URL(page.url()).searchParams;
      return [params.has("overviewFrom"), params.has("overviewTo"), params.get("from")];
    })
    .toEqual([false, false, expect.not.stringMatching(`^${SHOWN_DAY}T00:00:00.000Z$`)]);
  await expect(tableTab).toHaveAttribute("aria-selected", "true");

  await page.getByRole("tab", { name: "Graphical view" }).click();
  await expect(page.getByTestId("episodes-per-day-chart")).toBeVisible();
  await expect(page.getByTestId("episode-show-period")).toHaveCount(0);
});

import { expect, type Page, test } from "@playwright/test";

/**
 * Site-detector episode → Monitoring (ADR-099 D1/D2): the jump carries the
 * episode span in episodeId / episodeFrom / episodeTo and Monitoring paints it
 * as its own band, though no reading is flagged (every row scores 0.01, so no
 * score band exists). All BFF routes mocked; channel names are made up.
 *
 * The "Episode" card under the time series (ADR-099 D6) holds the note, the
 * shared detector evidence and, for a pair episode, the difference chart. The
 * detector id and channel keys of the fixtures are made up.
 */

const WINDOW_FROM = "2026-06-01T00:00:00.000Z";
const WINDOW_TO = "2026-06-03T00:00:00.000Z";
const BASE_QUERY = `from=${WINDOW_FROM}&to=${WINDOW_TO}&threshold=0.15&live=false&channel=probe_a%2Cprobe_b`;
const EPISODE_QUERY =
  "episodeId=rec-e2e-1&episodeFrom=2026-06-02T01:00:00.000Z&episodeTo=2026-06-02T05:00:00.000Z";

function isoAtHour(hour: number): string {
  const base = new Date(WINDOW_FROM).getTime();
  return new Date(base + hour * 3_600_000).toISOString().replace(".000Z", "+00:00");
}

function makeRows(count: number) {
  return Array.from({ length: count }, (_, i) => ({
    timestamp: isoAtHour(i),
    probe_a: 20 + (i % 5) * 0.1,
    probe_b: 55,
    anomaly_score: 0.01,
  }));
}

const PAIR_EVIDENCE = {
  episode_id: "rec-e2e-1",
  available: true,
  reason: null,
  detector_id: "zz_made_up_check",
  channels: ["probe_a", "probe_b"],
  duration_hours: 4,
  sample_count: 48,
  pair: {
    residual_mean: 2.5,
    clean_band_median: 0.4,
    clean_band_scale: 0.2,
    share_beyond_k: 0.75,
    k: 4,
    window_minutes: 90,
    regime: null,
    season: null,
    calibration: null,
  },
  facts: {},
  residual_description: "probe a − probe b",
  has_difference_view: true,
};

const NO_EVIDENCE = {
  episode_id: "rec-e2e-1",
  available: false,
  reason: "no_site_detector_episode",
  has_difference_view: false,
};

function makeSeries() {
  const points = Array.from({ length: 48 }, (_, i) => ({
    ts: isoAtHour(i),
    residual: i >= 25 && i <= 29 ? 2.5 : 0.3,
    centre: 0.4,
    lower: -0.4,
    upper: 1.2,
  }));
  return {
    episode_id: "rec-e2e-1",
    available: true,
    reason: null,
    detector_id: "zz_made_up_check",
    channels: ["probe_a", "probe_b"],
    residual_description: "probe a − probe b",
    k: 4,
    window_start: WINDOW_FROM,
    window_end: WINDOW_TO,
    window_clamped: false,
    downsampled: false,
    band_source: "current_params",
    calibrated_to: "2026-05-30T00:00:00Z",
    points,
  };
}

async function mockBff(page: Page, evidence: object = PAIR_EVIDENCE) {
  const rows = makeRows(48);
  // Registered first, so the specific routes below take precedence.
  await page.route("**/api/bff/**", (route) => route.fulfill({ json: {} }));
  await page.route("**/api/bff/readings/window**", (route) =>
    route.fulfill({ json: { rows, count: rows.length } }),
  );
  await page.route("**/api/bff/readings/recent**", (route) =>
    route.fulfill({
      json: {
        rows,
        count: rows.length,
        min_timestamp: rows[0].timestamp,
        max_timestamp: rows[rows.length - 1].timestamp,
      },
    }),
  );
  await page.route("**/api/bff/anomalies/enriched**", (route) =>
    route.fulfill({ json: { rows: [], count: 0, anomaly_count: 0 } }),
  );
  await page.route("**/api/bff/anomalies/episodes/*/detector-evidence**", (route) =>
    route.fulfill({ json: evidence }),
  );
  await page.route("**/api/bff/anomalies/episodes/*/detector-series**", (route) =>
    route.fulfill({ json: makeSeries() }),
  );
}

test("a jump with an episode paints its span on Monitoring with no flagged reading", async ({
  page,
}) => {
  await mockBff(page);
  await page.goto(`/monitoring?${BASE_QUERY}&${EPISODE_QUERY}`);

  const note = page.getByTestId("episode-jump-card").getByTestId("episode-jump-note");
  await expect(note).toBeVisible();
  await expect(note).toContainText("Episode from the alert: 2026-06-02T01:00 to 2026-06-02T05:00");
  await expect(page.getByTestId("uplot-chart")).toBeVisible();
  await expect(page.locator('[data-episode-band="true"]')).toHaveCount(1);

  await page.getByTestId("episode-jump-clear").click();

  await expect(note).toHaveCount(0);
  await expect(page.getByTestId("episode-jump-card")).toHaveCount(0);
  await expect(page.locator("[data-episode-band]")).toHaveCount(0);
  await expect(page).not.toHaveURL(/episodeId=|episodeFrom=|episodeTo=/);
  const url = new URL(page.url());
  expect(url.searchParams.has("episodeId")).toBe(false);
  expect(url.searchParams.has("episodeFrom")).toBe(false);
  expect(url.searchParams.has("episodeTo")).toBe(false);
  expect(url.searchParams.get("from")).toBe(WINDOW_FROM);
  expect(url.searchParams.get("to")).toBe(WINDOW_TO);
});

test("Monitoring without the episode keys shows no note", async ({ page }) => {
  await mockBff(page);
  await page.goto(`/monitoring?${BASE_QUERY}`);

  await expect(page.getByTestId("uplot-chart")).toBeVisible();
  await expect(page.getByTestId("episode-jump-note")).toHaveCount(0);
  await expect(page.locator("[data-episode-band]")).toHaveCount(0);
});

test("a jump from a pair episode shows its numbers and the difference chart", async ({ page }) => {
  await mockBff(page, PAIR_EVIDENCE);
  await page.goto(`/monitoring?${BASE_QUERY}&${EPISODE_QUERY}`);

  const card = page.getByTestId("episode-jump-card");
  await expect(card).toBeVisible();
  await expect(card.getByTestId("episode-jump-note")).toBeVisible();
  await expect(card.getByTestId("evidence-residual-mean")).toBeVisible();
  await expect(card.getByTestId("evidence-clean-band")).toBeVisible();
  await expect(card.getByTestId("evidence-share-beyond-k")).toBeVisible();
  await expect(card.getByTestId("episode-difference-chart")).toBeVisible();
  await expect(card.getByTestId("difference-band-source")).toBeVisible();
});

test("an episode without detector evidence shows the span and the empty evidence text, with no chart", async ({
  page,
}) => {
  let seriesRequests = 0;
  page.on("request", (request) => {
    if (request.url().includes("/detector-series")) seriesRequests += 1;
  });
  await mockBff(page, NO_EVIDENCE);
  await page.goto(`/monitoring?${BASE_QUERY}&${EPISODE_QUERY}`);

  const card = page.getByTestId("episode-jump-card");
  await expect(card.getByTestId("episode-jump-note")).toBeVisible();
  await expect(page.locator('[data-episode-band="true"]')).toHaveCount(1);
  await expect(card.getByTestId("detector-evidence-empty")).toBeVisible();
  await expect(card.getByTestId("episode-difference-chart")).toHaveCount(0);
  expect(seriesRequests).toBe(0);
});

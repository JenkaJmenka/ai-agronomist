import { expect, type Page, test } from "@playwright/test";

/**
 * Site-detector episode → Monitoring (ADR-099 D1/D2): the jump carries the
 * episode span in episodeId / episodeFrom / episodeTo and Monitoring paints it
 * as its own band, though no reading is flagged (every row scores 0.01, so no
 * score band exists). All BFF routes mocked; channel names are made up.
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

async function mockBff(page: Page) {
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
}

test("a jump with an episode paints its span on Monitoring with no flagged reading", async ({
  page,
}) => {
  await mockBff(page);
  await page.goto(`/monitoring?${BASE_QUERY}&${EPISODE_QUERY}`);

  const note = page.getByTestId("episode-jump-note");
  await expect(note).toBeVisible();
  await expect(note).toContainText("Episode from the alert: 2026-06-02T01:00 to 2026-06-02T05:00");
  await expect(page.getByTestId("uplot-chart")).toBeVisible();
  await expect(page.locator('[data-episode-band="true"]')).toHaveCount(1);

  await page.getByTestId("episode-jump-clear").click();

  await expect(note).toHaveCount(0);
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

import { expect, type Page, test } from "@playwright/test";

/**
 * Drift chart K on its own page (ADR-117 D2-D4): one paired input, one ongoing
 * episode and a year of hourly points. Every BFF route is mocked; the input id
 * and channel name are made up.
 */

const HOUR = 3_600_000;
const WEEK = 7 * 24 * HOUR;
const YEAR_END = "2026-11-30T23:00:00Z";
const YEAR_END_MS = Date.parse(YEAR_END);
const YEAR_START_MS = YEAR_END_MS - 52 * WEEK;
const ONSET_MS = YEAR_END_MS - 20 * 24 * HOUR;
const DETECTED = new Date(ONSET_MS + 5 * 24 * HOUR).toISOString().replace(".000Z", "+00:00");

const INPUT = {
  input_id: "zz_pair_1",
  kind: "paired_probes",
  target_channel: "zz_chan",
  status: "armed",
  status_reason: "Calibrated",
  updated_at: YEAR_END,
};

const EPISODE = {
  input_id: INPUT.input_id,
  episode_id: "zz_ep_1",
  target_channel: INPUT.target_channel,
  direction: "+",
  first_detected_ts: DETECTED,
  last_confirmed_ts: YEAR_END,
  onset_estimate_ts: new Date(ONSET_MS).toISOString(),
  offset_estimate: 0.8,
  input_status_at_detection: "armed",
  ongoing: true,
  armed: true,
};

function yearOfHourlyPoints() {
  const points = [];
  for (let ms = YEAR_START_MS; ms <= YEAR_END_MS; ms += HOUR) {
    const drift = Math.max(0, (ms - ONSET_MS) / (24 * HOUR)) * 0.05;
    const swing = Math.sin((ms / (24 * HOUR)) * 2 * Math.PI);
    points.push({
      ts: new Date(ms).toISOString(),
      target: 20 + swing + drift,
      reference: 20 + swing,
      residual: drift,
      dev: drift,
      s_pos: drift * 4,
      s_neg: 0,
    });
  }
  return points;
}

const SERIES = {
  input_id: INPUT.input_id,
  kind: "paired_probes",
  target_channel: INPUT.target_channel,
  unit: "u",
  status: "armed",
  alert_state: "enabled",
  min_shift: 0.3,
  alert_floor: 0.5,
  h: 4,
  sigma: 0.2,
  window_start: new Date(YEAR_START_MS).toISOString(),
  window_end: YEAR_END,
  points: yearOfHourlyPoints(),
  episodes: [
    {
      first_detected_ts: DETECTED,
      last_confirmed_ts: YEAR_END,
      direction: "+",
      label: null,
    },
  ],
  replay_mismatch: 0,
  reason: null,
};

async function mockBff(page: Page) {
  // Registered first, so the specific routes below take precedence.
  await page.route("**/api/bff/**", (route) => route.fulfill({ json: {} }));
  await page.route(/\/api\/bff\/drift-watch\/inputs(\?|$)/, (route) =>
    route.fulfill({ json: [INPUT] }),
  );
  await page.route(/\/api\/bff\/drift-watch\/episodes(\?|$)/, (route) =>
    route.fulfill({ json: [EPISODE] }),
  );
  await page.route(/\/api\/bff\/drift-watch\/inputs\/[^?]+\/series(\?|$)/, (route) =>
    route.fulfill({ json: SERIES }),
  );
}

test("opens a drift episode chart, moves the window with the keyboard and keeps it after a reload", async ({
  page,
}) => {
  await mockBff(page);
  const query = new URLSearchParams({
    tenant: "tenant_1",
    gh: "gh_A",
    input_id: INPUT.input_id,
    episode: DETECTED,
    direction: "+",
  });
  await page.goto(`/drift-watch/chart?${query.toString()}`);

  for (const id of ["drift-k", "headline-gap", "year-strip", "chart-main", "chart-score"]) {
    await expect(page.getByTestId(id)).toBeVisible();
  }

  const handle = page.getByTestId("year-handle-to");
  const before = await handle.getAttribute("aria-valuetext");
  await handle.focus();
  await handle.press("ArrowLeft");

  await expect(page).toHaveURL(/chartFrom=/);
  await expect(page).toHaveURL(/chartTo=/);
  const valueText = await handle.getAttribute("aria-valuetext");
  expect(valueText).toBeTruthy();
  expect(valueText).not.toBe(before);

  await page.reload();
  await expect(page.getByTestId("year-handle-to")).toHaveAttribute(
    "aria-valuetext",
    valueText ?? "",
  );

  await page.getByTestId("chart-back").click();
  await expect(page).toHaveURL(/\/drift-watch\?/);
  const url = new URL(page.url());
  expect(url.pathname).toBe("/drift-watch");
  expect(url.searchParams.get("input_id")).toBe(INPUT.input_id);
  expect(url.searchParams.get("episode")).toBe(DETECTED);
});

const CHART_IDS = ["chart-main", "chart-score"] as const;

/** Left edge in viewport pixels of year-plot and of each K chart's uPlot plot area. */
async function leftEdges(page: Page) {
  return page.evaluate((ids) => {
    const left = (selector: string) =>
      document.querySelector(selector)?.getBoundingClientRect().left ?? Number.NaN;
    return {
      yearPlot: left('[data-testid="year-plot"]'),
      main: left(`[data-testid="${ids[0]}"] .uplot .u-over`),
      score: left(`[data-testid="${ids[1]}"] .uplot .u-over`),
    };
  }, CHART_IDS);
}

test("drags the window with the mouse without rebuilding the charts", async ({ page }) => {
  await mockBff(page);
  const query = new URLSearchParams({
    tenant: "tenant_1",
    gh: "gh_A",
    input_id: INPUT.input_id,
    episode: DETECTED,
    direction: "+",
  });
  await page.goto(`/drift-watch/chart?${query.toString()}`);
  for (const id of CHART_IDS) {
    await expect(page.getByTestId(id).locator(".uplot")).toHaveCount(1);
  }
  await expect(page.getByTestId("year-window")).toBeVisible();

  // The rows line up: the year strip's plot starts where both charts' plot areas start.
  const edges = await leftEdges(page);
  console.log(`left edges: ${JSON.stringify(edges)}`);
  expect(Math.abs(edges.yearPlot - edges.main)).toBeLessThanOrEqual(1);
  expect(Math.abs(edges.score - edges.main)).toBeLessThanOrEqual(1);

  // Mark each uPlot root; a rebuild replaces the node and loses the mark.
  await page.evaluate((ids) => {
    for (const id of ids) {
      const root = document.querySelector<HTMLElement>(`[data-testid="${id}"] .uplot`);
      if (root) root.dataset.e2eMark = "kept";
    }
  }, CHART_IDS);
  const shotBefore = await page.getByTestId("chart-main").screenshot();

  const box = await page.getByTestId("year-window").boundingBox();
  if (!box) throw new Error("year-window has no box");
  const x = box.x + box.width / 2;
  const y = box.y + box.height / 2;
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x - 60, y, { steps: 3 });
  await page.mouse.move(x - 140, y, { steps: 3 });
  expect(new URL(page.url()).searchParams.has("chartFrom")).toBe(false);
  await page.mouse.up();

  await expect(page).toHaveURL(/chartFrom=/);
  await expect(page).toHaveURL(/chartTo=/);
  for (const id of CHART_IDS) {
    await expect(page.getByTestId(id).locator('.uplot[data-e2e-mark="kept"]')).toHaveCount(1);
  }
  const shotAfter = await page.getByTestId("chart-main").screenshot();
  expect(shotAfter.equals(shotBefore)).toBe(false);
});

test("opens the full-width chart from the panel and comes back to the same episode", async ({
  page,
}) => {
  await mockBff(page);
  // `refresh` is one of DASHBOARD_QUERY_KEYS (web/lib/dashboardQuery.ts): it survives the round trip.
  await page.goto("/drift-watch?tenant=tenant_1&gh=gh_A&refresh=60");

  const row = page.getByTestId("drift-episode-row");
  await expect(row).toHaveCount(1);
  // The first cell holds no control, so the click opens the row's episode.
  await row.locator("td").first().click();

  const panel = page.getByTestId("drift-panel");
  await expect(panel).toBeVisible();
  await expect(panel.getByTestId("drift-thumbnail")).toBeVisible();
  const open = panel.getByTestId("drift-open-full");
  await expect(open).toHaveText("Open full width");
  await open.click();

  await expect(page).toHaveURL(/\/drift-watch\/chart\?/);
  const chartUrl = new URL(page.url());
  expect(chartUrl.pathname).toBe("/drift-watch/chart");
  expect(chartUrl.searchParams.get("input_id")).toBe(INPUT.input_id);
  expect(chartUrl.searchParams.get("episode")).toBe(DETECTED);
  expect(chartUrl.searchParams.get("direction")).toBe("+");
  expect(chartUrl.searchParams.get("refresh")).toBe("60");
  await expect(page.getByTestId("chart-main")).toBeVisible();

  await page.getByTestId("chart-back").click();
  await expect(page).toHaveURL(/\/drift-watch\?/);
  const backUrl = new URL(page.url());
  expect(backUrl.pathname).toBe("/drift-watch");
  expect(backUrl.searchParams.get("input_id")).toBe(INPUT.input_id);
  expect(backUrl.searchParams.get("episode")).toBe(DETECTED);
  expect(backUrl.searchParams.get("direction")).toBe("+");
  expect(backUrl.searchParams.get("refresh")).toBe("60");
  const back = page.getByTestId("drift-panel");
  await expect(back).toBeVisible();
  await expect(back.getByRole("heading")).toHaveText(`Episode · ${INPUT.target_channel} ↑`);
  await expect(back.getByTestId("drift-thumbnail")).toBeVisible();
});

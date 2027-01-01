import { type Browser, expect, type Page, type Route, test } from "@playwright/test";

/**
 * Drift chart K on its own page (ADR-117 D2-D4, A1-A6): one paired input, one
 * ongoing episode and a year of hourly points. Every BFF route is mocked; the
 * input id and channel name are made up. The target drifts up 0.05 per day from
 * ONSET (20 days before the year's end), on top of a daily swing of amplitude 1
 * shared with the reference.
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

const YEAR_POINTS = yearOfHourlyPoints();
const YEAR_POINT_MS = YEAR_POINTS.map((p) => Date.parse(p.ts));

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
  points: YEAR_POINTS,
  episodes: [
    {
      first_detected_ts: DETECTED,
      onset_ts: EPISODE.onset_estimate_ts,
      last_confirmed_ts: YEAR_END,
      direction: "+",
      label: null,
    },
  ],
  replay_mismatch: 0,
  reason: null,
};

/** The series requests the page sent, and a way to hold some of them (ADR-117 L1). */
interface SeriesMock {
  /** Every series request in the order sent, held ones included. */
  readonly requests: URL[];
  /** Answer every held request and stop holding. */
  readonly release: () => Promise<void>;
}

/** Weeks between a request's start and end; null for the server default (no start/end). */
function spanWeeks(url: URL): number | null {
  const start = url.searchParams.get("start");
  const end = url.searchParams.get("end");
  return start && end ? (Date.parse(end) - Date.parse(start)) / WEEK : null;
}

/** The year request: start and end 52 weeks apart. */
const isYearRequest = (url: URL) => spanWeeks(url) === 52;

async function mockBff(page: Page, hold: (url: URL) => boolean = () => false): Promise<SeriesMock> {
  const requests: URL[] = [];
  const held: Route[] = [];
  let holding = true;
  // Registered first, so the specific routes below take precedence.
  await page.route("**/api/bff/**", (route) => route.fulfill({ json: {} }));
  await page.route(/\/api\/bff\/drift-watch\/inputs(\?|$)/, (route) =>
    route.fulfill({ json: [INPUT] }),
  );
  await page.route(/\/api\/bff\/drift-watch\/episodes(\?|$)/, (route) =>
    route.fulfill({ json: [EPISODE] }),
  );
  await page.route(/\/api\/bff\/drift-watch\/inputs\/[^?]+\/series(\?|$)/, (route) => {
    const url = new URL(route.request().url());
    requests.push(url);
    if (holding && hold(url)) {
      held.push(route);
      return;
    }
    return route.fulfill({ json: seriesFor(url) });
  });
  return {
    requests,
    release: async () => {
      holding = false;
      for (const route of held.splice(0)) {
        await route.fulfill({ json: seriesFor(new URL(route.request().url())) });
      }
    },
  };
}

/**
 * The series as the backend answers the request: with `start` and `end` the points inside them,
 * without them the last 13 weeks ending at YEAR_END (the server default the panel asks for).
 */
function seriesFor(url: URL) {
  const start = url.searchParams.get("start");
  const end = url.searchParams.get("end");
  const fromMs = start && end ? Date.parse(start) : YEAR_END_MS - 13 * WEEK;
  const toMs = start && end ? Date.parse(end) : YEAR_END_MS;
  return {
    ...SERIES,
    window_start: start && end ? start : new Date(fromMs).toISOString(),
    window_end: start && end ? end : YEAR_END,
    points: YEAR_POINTS.filter((_, i) => YEAR_POINT_MS[i] >= fromMs && YEAR_POINT_MS[i] <= toMs),
  };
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
  const series = await mockBff(page);
  // `refresh` is one of DASHBOARD_QUERY_KEYS (web/lib/dashboardQuery.ts): it survives the round trip.
  await page.goto("/drift-watch?tenant=tenant_1&gh=gh_A&refresh=60");

  const row = page.getByTestId("drift-episode-row");
  await expect(row).toHaveCount(1);
  // The row's sparkline has loaded the last 13 weeks before the click.
  await expect(row.getByTestId("drift-sparkline")).toBeVisible();
  const requestsBefore = series.requests.length;
  // The first cell holds no control, so the click opens the row's episode.
  await row.locator("td").first().click();

  const panel = page.getByTestId("drift-panel");
  await expect(panel).toBeVisible();
  await expect(panel.getByTestId("drift-thumbnail")).toBeVisible();
  // The thumbnail reuses the sparkline's series: no request of its own (ADR-117 L4).
  expect(series.requests.length).toBe(requestsBefore);
  // 13 weeks of hourly lines: the thumbnail draws their 24 h mean, flat before the drift, and the
  // gap shaded, not a solid block (ADR-117 A3). The drift starts at x of about 343 of 400.
  await expect(panel.getByTestId("thumbnail-area")).toHaveCount(1);
  const targetPath = (await panel.getByTestId("thumbnail-target").getAttribute("d")) ?? "";
  const early = targetPath
    .split(/(?=[ML])/)
    .map((part) => part.slice(1).trim().split(" ").map(Number))
    .filter(([x]) => x < 200)
    .map(([, y]) => y);
  console.log(
    `thumbnail: ${early.length} vertices with x < 200, y span ${Math.max(...early) - Math.min(...early)}`,
  );
  expect(early.length).toBeGreaterThan(100);
  expect(Math.max(...early) - Math.min(...early)).toBeLessThanOrEqual(3);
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

/** Viewport boxes of the rows' plot areas, the line labels and the y titles of one chart. */
async function chartBoxes(page: Page, id: string) {
  return page.evaluate((testId) => {
    const chart = document.querySelector(`[data-testid="${testId}"]`);
    const over = chart?.querySelector(".uplot .u-over")?.getBoundingClientRect();
    const box = (el: Element) => {
      const r = el.getBoundingClientRect();
      return { left: r.left, right: r.right, top: r.top, bottom: r.bottom };
    };
    return {
      chart: chart ? box(chart) : null,
      over: over ? { left: over.left, right: over.right, top: over.top } : null,
      labels: [...(chart?.querySelectorAll('[data-testid="line-label"]') ?? [])].map((el) => ({
        text: el.textContent,
        ...box(el),
      })),
      titles: [...(chart?.querySelectorAll('[data-testid="y-title"]') ?? [])].map((el) => {
        const style = getComputedStyle(el);
        return {
          text: el.textContent,
          ...box(el),
          fontSize: Number.parseFloat(style.fontSize),
          transform: style.transform,
          writingMode: style.writingMode,
          visible: style.visibility !== "hidden" && el.getBoundingClientRect().width > 0,
        };
      }),
    };
  }, id);
}

test("shows a readable chart by default and the 24 h mean for a wider window", async ({ page }) => {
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

  // (a) 3 weeks starting 3 days before the episode start (ONSET = 2026-11-10T23:00Z).
  await expect(page.getByTestId("year-handle-from")).toHaveAttribute(
    "aria-valuetext",
    "2026-11-07",
  );
  await expect(page.getByTestId("year-handle-to")).toHaveAttribute("aria-valuetext", "2026-11-28");
  expect(new URL(page.url()).searchParams.has("chartFrom")).toBe(false);

  // (b) raw readings at 3 weeks.
  const main = page.getByTestId("chart-main");
  await expect(main).toHaveAttribute("data-resolution", "raw");
  await expect(page.getByTestId("main-resolution")).toHaveCount(0);

  // (c) dev rises 0.05 per day from ONSET, 20 days before the end of the data.
  await expect(page.getByTestId("headline-speed")).toHaveText("+0.05 u/day");
  await expect(page.getByTestId("headline-days")).toHaveText("20 days");

  // The y titles and the labels wait for the first draw.
  await expect(main.getByTestId("y-title")).toHaveCount(1);
  await expect(page.getByTestId("chart-score").getByTestId("y-title")).toHaveCount(1);

  const expectedTitle = { "chart-main": "u", "chart-score": "σ" } as const;
  for (const id of CHART_IDS) {
    const b = await chartBoxes(page, id);
    console.log(`${id}: ${JSON.stringify(b)}`);
    if (!b.chart || !b.over) throw new Error(`${id} has no plot`);
    // (d) every label in the gutter: right of the plot, inside the chart.
    expect(b.labels.length).toBeGreaterThan(0);
    for (const label of b.labels) {
      expect(label.left).toBeGreaterThanOrEqual(b.over.right);
      expect(label.right).toBeLessThanOrEqual(b.chart.right);
    }
    // (e) one horizontal, readable title above the axis column.
    expect(b.titles).toHaveLength(1);
    const [title] = b.titles;
    expect(title.text).toBe(expectedTitle[id]);
    expect(title.visible).toBe(true);
    expect(title.fontSize).toBeGreaterThanOrEqual(12);
    expect(title.transform).toBe("none");
    expect(title.writingMode).toBe("horizontal-tb");
    expect(title.right).toBeLessThanOrEqual(b.over.left);
    expect(b.over.top - title.bottom).toBeGreaterThanOrEqual(8);
  }

  // (f) the three rows share one left and one right edge.
  const edges = await page.evaluate((ids) => {
    const rect = (selector: string) => document.querySelector(selector)?.getBoundingClientRect();
    const year = rect('[data-testid="year-plot"]');
    const m = rect(`[data-testid="${ids[0]}"] .uplot .u-over`);
    const sc = rect(`[data-testid="${ids[1]}"] .uplot .u-over`);
    return {
      yearLeft: year?.left ?? Number.NaN,
      mainLeft: m?.left ?? Number.NaN,
      scoreLeft: sc?.left ?? Number.NaN,
      yearRight: year?.right ?? Number.NaN,
      mainRight: m?.right ?? Number.NaN,
      scoreRight: sc?.right ?? Number.NaN,
    };
  }, CHART_IDS);
  console.log(`row edges: ${JSON.stringify(edges)}`);
  expect(Math.abs(edges.yearLeft - edges.mainLeft)).toBeLessThanOrEqual(1);
  expect(Math.abs(edges.scoreLeft - edges.mainLeft)).toBeLessThanOrEqual(1);
  expect(Math.abs(edges.yearRight - edges.mainRight)).toBeLessThanOrEqual(1);
  expect(Math.abs(edges.scoreRight - edges.mainRight)).toBeLessThanOrEqual(1);

  // (g) 5 weeks: the 24 h mean, reached through the data without rebuilding either chart.
  await page.evaluate((ids) => {
    for (const id of ids) {
      const root = document.querySelector<HTMLElement>(`[data-testid="${id}"] .uplot`);
      if (root) root.dataset.e2eMark = "kept";
    }
  }, CHART_IDS);
  const from = page.getByTestId("year-handle-from");
  await from.focus();
  await from.press("Shift+ArrowLeft");
  await from.press("Shift+ArrowLeft");
  await expect(from).toHaveAttribute("aria-valuetext", "2026-10-24");
  await expect(main).toHaveAttribute("data-resolution", "mean24h");
  await expect(page.getByTestId("main-resolution")).toBeVisible();
  for (const id of CHART_IDS) {
    await expect(page.getByTestId(id).locator('.uplot[data-e2e-mark="kept"]')).toHaveCount(1);
  }
});

const EPISODE_QUERY = new URLSearchParams({
  tenant: "tenant_1",
  gh: "gh_A",
  input_id: INPUT.input_id,
  episode: DETECTED,
  direction: "+",
});

/** Mark each uPlot root of the K charts; a rebuild replaces the node and loses the mark. */
async function markCharts(page: Page) {
  await page.evaluate((ids) => {
    for (const id of ids) {
      const root = document.querySelector<HTMLElement>(`[data-testid="${id}"] .uplot`);
      if (root) root.dataset.e2eMark = "kept";
    }
  }, CHART_IDS);
}

test("draws the numbers and the charts while the year is still loading", async ({ page }) => {
  const series = await mockBff(page, isYearRequest);
  await page.goto(`/drift-watch/chart?${EPISODE_QUERY.toString()}`);

  for (const id of ["headline-gap", "chart-main", "chart-score"]) {
    await expect(page.getByTestId(id)).toBeVisible();
  }
  for (const id of CHART_IDS) {
    await expect(page.getByTestId(id).locator(".uplot")).toHaveCount(1);
  }
  await expect(page.getByTestId("year-strip-loading")).toBeVisible();
  await expect(page.getByTestId("year-window")).toHaveCount(0);
  await expect(page.getByTestId("headline-gap-caption")).toContainText("gap at end of data");
  await expect(page.getByTestId("drift-k")).toHaveAttribute("data-source", "tail");
  expect(series.requests.some(isYearRequest)).toBe(true);
  await markCharts(page);

  await series.release();
  await expect(page.getByTestId("year-window")).toBeVisible();
  await expect(page.getByTestId("year-strip-loading")).toHaveCount(0);
  for (const id of CHART_IDS) {
    await expect(page.getByTestId(id).locator('.uplot[data-e2e-mark="kept"]')).toHaveCount(1);
  }

  const handle = page.getByTestId("year-handle-to");
  await handle.focus();
  await handle.press("ArrowLeft");
  await expect(page).toHaveURL(/chartFrom=/);
  await expect(page).toHaveURL(/chartTo=/);
});

test("loads the selected window alone when it is older than the last 13 weeks", async ({
  page,
}) => {
  const series = await mockBff(page, isYearRequest);
  const chartFrom = new Date(YEAR_END_MS - 30 * WEEK).toISOString();
  const chartTo = new Date(YEAR_END_MS - 27 * WEEK).toISOString();
  const query = new URLSearchParams(EPISODE_QUERY);
  query.set("chartFrom", chartFrom);
  query.set("chartTo", chartTo);
  await page.goto(`/drift-watch/chart?${query.toString()}`);

  await expect(page.getByTestId("chart-main")).toBeVisible();
  await expect(page.getByTestId("drift-k")).toHaveAttribute("data-source", "window");
  await expect(page.getByTestId("year-strip-loading")).toBeVisible();
  const windowRequests = series.requests.filter(
    (url) => url.searchParams.get("start") === chartFrom && url.searchParams.get("end") === chartTo,
  );
  expect(windowRequests).toHaveLength(1);
  await series.release();
});

/** Screenshot of the main chart's canvas in a fresh context of the given browser locale. */
async function mainCanvasIn(browser: Browser, locale: string): Promise<Buffer> {
  const use = test.info().project.use;
  const context = await browser.newContext({
    locale,
    viewport: { width: 1280, height: 900 },
    baseURL: use.baseURL,
    storageState: use.storageState,
  });
  try {
    const page = await context.newPage();
    expect(await page.evaluate(() => navigator.language)).toBe(locale);
    await mockBff(page);
    await page.goto(`/drift-watch/chart?${EPISODE_QUERY.toString()}`);
    await expect(page.getByTestId("year-window")).toBeVisible();
    const main = page.getByTestId("chart-main");
    await expect(main.getByTestId("y-title")).toHaveCount(1);
    return await main.locator("canvas").first().screenshot();
  } finally {
    await context.close();
  }
}

test("prints the y axis with a dot in a comma locale", async ({ browser }) => {
  const comma = await mainCanvasIn(browser, "de-DE");
  const dot = await mainCanvasIn(browser, "en-US");
  expect(comma.equals(dot)).toBe(true);
});

/** A fraction printed with a dot, e.g. "20.5" or "-0.25". */
const DOT_FRACTION = /^-?[0-9]+[.][0-9]+$/;
/** A digit, a comma and a digit: a decimal (or grouping) comma. */
const DIGIT_COMMA_DIGIT = /[0-9],[0-9]/;
/** A fraction printed with either separator. */
const ANY_FRACTION = /^-?[0-9]+[.,][0-9]+$/;

/**
 * Every string drawn with fillText on any canvas of the chart page, in a fresh context of the
 * given browser locale (ADR-118 D5). The page's BFF routes are mocked as in the other tests.
 */
async function canvasTextIn(browser: Browser, locale: string): Promise<string[]> {
  const use = test.info().project.use;
  const context = await browser.newContext({
    locale,
    viewport: { width: 1280, height: 900 },
    baseURL: use.baseURL,
    storageState: use.storageState,
  });
  try {
    const page = await context.newPage();
    await page.addInitScript(() => {
      const drawn: string[] = [];
      (window as unknown as { __drawnText: string[] }).__drawnText = drawn;
      const original = CanvasRenderingContext2D.prototype.fillText;
      CanvasRenderingContext2D.prototype.fillText = function (
        this: CanvasRenderingContext2D,
        text: string,
        x: number,
        y: number,
        maxWidth?: number,
      ) {
        drawn.push(String(text));
        if (maxWidth === undefined) original.call(this, text, x, y);
        else original.call(this, text, x, y, maxWidth);
      };
    });
    expect(await page.evaluate(() => navigator.language)).toBe(locale);
    await mockBff(page);
    await page.goto(`/drift-watch/chart?${EPISODE_QUERY.toString()}`);
    await expect(page.getByTestId("chart-main").locator(".uplot")).toHaveCount(1);
    await expect(page.getByTestId("chart-score").locator(".uplot")).toHaveCount(1);
    await expect(page.getByTestId("year-window")).toBeVisible();
    const read = () =>
      page.evaluate(() => [...(window as unknown as { __drawnText: string[] }).__drawnText]);
    // The y ticks of this fixture include a fraction: wait until one has been drawn, with either
    // separator, so a comma reaches the assertions below instead of a timeout.
    await expect.poll(async () => (await read()).some((t) => ANY_FRACTION.test(t))).toBe(true);
    const drawn = await read();
    console.log(`canvas text in ${locale}: ${JSON.stringify([...new Set(drawn)])}`);
    return drawn;
  } finally {
    await context.close();
  }
}

test("draws no decimal comma on the chart canvases in a comma locale", async ({ browser }) => {
  for (const locale of ["ru-RU", "de-DE"]) {
    const drawn = await canvasTextIn(browser, locale);
    expect(drawn.filter((t) => DOT_FRACTION.test(t)).length, locale).toBeGreaterThan(0);
    expect(
      drawn.filter((t) => DIGIT_COMMA_DIGIT.test(t)),
      locale,
    ).toEqual([]);
  }
});

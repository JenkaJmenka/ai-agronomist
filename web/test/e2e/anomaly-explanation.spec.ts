import { expect, test } from "@playwright/test";

/** ADR-018 §8: one-line explanation on each episode, detail in a sheet / side panel. All BFF mocked. */

const START = "2026-12-25T09:55:00+00:00";
const END = "2026-12-25T10:40:00+00:00";
const RECORD_ID = "rec-humidity-1";

function isoAtHour(hour: number): string {
  const base = new Date("2026-12-25T00:00:00Z").getTime();
  return new Date(base + hour * 3_600_000).toISOString().replace(".000Z", "+00:00");
}

const RECENT = (() => {
  const rows = Array.from({ length: 48 }, (_, i) => ({
    timestamp: isoAtHour(i),
    temperature: 21,
    humidity: 60,
    anomaly_score: i % 24 === 0 ? 0.9 : null,
  }));
  return {
    rows,
    count: rows.length,
    min_timestamp: rows[0].timestamp,
    max_timestamp: rows.at(-1)?.timestamp ?? null,
  };
})();

const EPISODES = {
  episodes: [
    {
      episode_id: `humidity:statistical:drop:${START}`,
      channel: "humidity",
      detector: "statistical",
      direction: "drop",
      start_ts: START,
      end_ts: END,
      duration_seconds: 2700,
      sample_count: 10,
      peak_score: 0.85,
      peak_ts: "2026-12-25T10:00:00+00:00",
      severity: "warning",
      first_value: 32.0,
      last_value: 30.0,
      peak_value: 29.0,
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
      record_id: RECORD_ID,
      explanation_status: "explained",
      likely_cause_label: "Vent stuck closed",
      explanation_confidence: "medium",
    },
  ],
  episode_count: 1,
  anomaly_count: 13,
  threshold: 0.5,
  score_scale_version: 2,
};

const EXPLANATION = {
  episode_id: `humidity:statistical:drop:${START}`,
  status: "explained",
  likely_cause_label: "Vent stuck closed",
  confidence: "medium",
  provider: "anthropic",
  model: "claude-test",
  evidence: { items: [{ ref: "ev1", metric: "humidity", delta: 12.5 }] },
  result: {
    hypotheses: [
      { code: "vent", label: "Vent stuck closed", confidence: "medium", supports: ["ev1"] },
    ],
    missing_data: [{ what: "Vent position log" }],
    checks: [{ step: "Inspect the vent motor" }],
  },
};

test.beforeEach(async ({ page }) => {
  await page.route("**/api/bff/readings/recent**", (r) => r.fulfill({ json: RECENT }));
  await page.route("**/api/bff/anomalies/enriched**", (r) =>
    r.fulfill({ json: { rows: [], count: 0, anomaly_count: 13 } }),
  );
  await page.route("**/api/bff/anomalies/episodes?**", (r) => r.fulfill({ json: EPISODES }));
  await page.route(
    (url) => /\/api\/bff\/anomalies\/episodes\/[^/]+\/explanation$/.test(url.pathname),
    (r) => {
      const params = new URL(r.request().url()).searchParams;
      if (params.get("tenant_id") !== "tenant_e2e" || params.get("greenhouse_id") !== "gh_e2e") {
        return r.fulfill({ status: 422, json: { detail: "scope required" } });
      }
      return r.fulfill({ json: EXPLANATION });
    },
  );
  await page.route("**/api/bff/readings/anomalies-in-window**", (r) =>
    r.fulfill({ json: { rows: [], anomaly_count: 13, total_count: 48 } }),
  );
  await page.route("**/api/bff/anomalies/episodes/spans**", (r) =>
    r.fulfill({ json: { spans: [], span_count: 0, truncated: false, threshold: 0.5 } }),
  );
});

async function openDetail(page: import("@playwright/test").Page) {
  await page.goto("/anomalies?tenant=tenant_e2e&gh=gh_e2e");
  await page.getByTestId("explanation-line").click();
  await expect(page.getByRole("dialog")).toBeVisible();
  // The panel slides in; measure only once its own animation has finished
  // (no subtree: skeletons of the page or of the dialog's content are not awaited).
  await page
    .getByRole("dialog")
    .evaluate((el) => Promise.all(el.getAnimations().map((a) => a.finished)));
}

test("below md the dialog fills the viewport", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await openDetail(page);
  const box = await page.getByRole("dialog").boundingBox();
  expect(box).toEqual({ x: 0, y: 0, width: 390, height: 844 });
});

test("from md up the dialog sits beside a visible episode list", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await openDetail(page);
  await expect(page.getByRole("dialog")).toBeVisible();
  await expect(page.getByTestId("episode-table")).toBeVisible();
  await expect(page.getByTestId("explanation-checks")).toContainText("Inspect the vent motor");
});

test("clicking the line does not toggle the episode; Esc closes the dialog", async ({ page }) => {
  await openDetail(page);
  expect(
    await page
      .locator("details")
      .first()
      .evaluate((d: HTMLDetailsElement) => d.open),
  ).toBe(false);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page).not.toHaveURL(/explanation=/);
});

test("reloading with the URL param reopens the same dialog", async ({ page }) => {
  await openDetail(page);
  await expect(page).toHaveURL(new RegExp(`explanation=${RECORD_ID}`));
  await page.reload();
  await expect(page.getByRole("dialog")).toBeVisible();
  await expect(page.getByTestId("explanation-hypotheses")).toContainText("Vent stuck closed");
});

test("the dialog opens from the URL while the episode list is still loading", async ({ page }) => {
  let release: () => void = () => {};
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route("**/api/bff/anomalies/episodes?**", async (r) => {
    await gate;
    await r.fulfill({ json: EPISODES });
  });
  await page.goto(`/anomalies?tenant=tenant_e2e&gh=gh_e2e&explanation=${RECORD_ID}`);
  await expect(page.getByRole("dialog")).toBeVisible();
  await expect(page.getByTestId("explanation-hypotheses")).toContainText("Vent stuck closed");
  await expect(page.getByTestId("episode-table")).toHaveCount(0);
  release();
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

test("the detail opens while the episode overview is still loading", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  let release: () => void = () => {};
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route("**/api/bff/anomalies/episodes/spans**", async (r) => {
    await gate;
    await r.fulfill({ json: { spans: [], span_count: 0, truncated: false, threshold: 0.5 } });
  });
  await openDetail(page);
  await expect(page.getByTestId("episode-overview-loading")).toBeVisible();
  await expect(page.getByRole("dialog")).toBeVisible();
  await expect(page.getByTestId("explanation-hypotheses")).toContainText("Vent stuck closed");
  release();
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

test("switching to Samples clears the explanation param", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await openDetail(page);
  await page.getByTestId("chart-anomaly-mode").getByRole("button", { name: "Samples" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page).not.toHaveURL(/explanation=/);
});

test("opening the panel does not change the page width: the panel overlaps it", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/anomalies?tenant=tenant_e2e&gh=gh_e2e");
  const table = page.getByTestId("episode-table");
  await expect(table).toBeVisible();
  const before = await table.boundingBox();
  await page.getByTestId("explanation-line").click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page
    .getByRole("dialog")
    .evaluate((el) => Promise.all(el.getAnimations().map((a) => a.finished)));
  const after = await table.boundingBox();
  const dialog = await page.getByRole("dialog").boundingBox();
  expect(after?.width).toBe(before?.width);
  // It overlaps: the panel starts left of the table's right edge.
  expect(dialog?.x ?? 9999).toBeLessThan((after?.x ?? 0) + (after?.width ?? 0));
});

test("switching to Table view keeps the explanation", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await openDetail(page);
  const tab = page.getByRole("tab", { name: "Table view" });
  await expect(tab).toBeAttached();
  // The panel overlaps the page (it may cover the tab), so switch the view without a pointer hit.
  await tab.dispatchEvent("click");
  await expect(page.getByRole("dialog")).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`explanation=${RECORD_ID}`));
});

test("switching to Table view keeps the explanation at 768x1024", async ({ page }) => {
  await page.setViewportSize({ width: 768, height: 1024 });
  await openDetail(page);
  const tab = page.getByRole("tab", { name: "Table view" });
  await expect(tab).toBeAttached();
  // The panel overlaps the page (it may cover the tab), so switch the view without a pointer hit.
  await tab.dispatchEvent("click");
  await expect(page.getByRole("dialog")).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`explanation=${RECORD_ID}`));
});

test("the explanation request carries the URL scope", async ({ page }) => {
  const requested = page.waitForRequest((req) => /\/explanation(\?|$)/.test(req.url()));
  await openDetail(page);
  const params = new URL((await requested).url()).searchParams;
  expect(params.get("tenant_id")).toBe("tenant_e2e");
  expect(params.get("greenhouse_id")).toBe("gh_e2e");
});

test("a 404 shows the empty state", async ({ page }) => {
  await page.route(
    (url) => url.pathname.endsWith("/explanation"),
    (r) => r.fulfill({ status: 404, json: { detail: "not found" } }),
  );
  await openDetail(page);
  await expect(page.getByTestId("explanation-empty")).toBeVisible();
});

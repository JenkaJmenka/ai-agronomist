import { expect, test } from "@playwright/test";

/** P2/P1 deferred items: fault labels (G4), server groups (G3),
 *  channel-aware Monitoring jump, virtualized tables. All BFF mocked. */

function isoAtHour(hour: number): string {
  const base = new Date("2026-06-01T00:00:00Z").getTime();
  return new Date(base + hour * 3_600_000).toISOString().replace(".000Z", "+00:00");
}

function makeRows(count: number, scoredEvery: number) {
  return Array.from({ length: count }, (_, i) => ({
    timestamp: isoAtHour(i),
    temperature: 21 + (i % 10) * 0.1,
    humidity: 60,
    anomaly_score: i % scoredEvery === 0 ? 0.9 : null,
  }));
}

function mockRecent(rows: ReturnType<typeof makeRows>) {
  return {
    rows,
    count: rows.length,
    min_timestamp: rows[0]?.timestamp ?? null,
    max_timestamp: rows.at(-1)?.timestamp ?? null,
  };
}

test("top anomalies show G4 fault labels and channel-aware jump", async ({ page }) => {
  const rows = makeRows(48, 24); // 2 anomalies
  await page.route("**/api/bff/readings/recent**", (route) =>
    route.fulfill({ json: mockRecent(rows) }),
  );
  await page.route("**/api/bff/anomalies/enriched**", (route) =>
    route.fulfill({
      json: {
        rows: [
          {
            timestamp: rows[0].timestamp,
            anomaly_score: 0.9,
            fault_type: "spike_fault",
            root_cause: "Fan failure",
            reasoning: "Transient spike: temperature deviated beyond the rolling MAD threshold",
            affected_sensors: ["temperature"],
            incident_id: "inc-1",
          },
        ],
        count: 1,
        anomaly_count: 2,
      },
    }),
  );

  await page.goto("/anomalies");
  // The landing view now opens on merged episodes; these assertions
  // cover the flat per-sample table, which is one toggle away.
  await page.getByTestId("chart-anomaly-mode").getByRole("button", { name: "Samples" }).click();
  await expect(page.getByTestId("fault-type").first()).toHaveText("Spike fault");
  await expect(page.getByTestId("reasoning").first()).toContainText("Transient spike");

  const jump = page.getByRole("link", { name: `Open ${rows[0].timestamp} in Monitoring` }).first();
  await expect(jump).toHaveAttribute("href", /channel=temperature/);
});

test("monitoring channel deep link pre-selects the toggle", async ({ page }) => {
  const rows = makeRows(48, 100);
  await page.route("**/api/bff/readings/window**", (route) =>
    route.fulfill({ json: { rows, count: rows.length } }),
  );

  await page.goto(
    "/monitoring?from=2026-06-01T00:00:00.000Z&to=2026-06-03T00:00:00.000Z&channel=temperature",
  );
  const toggles = page.getByTestId("channel-toggles");
  await expect(toggles.getByRole("checkbox", { name: "Air Temp", exact: true })).toBeChecked();
  await expect(toggles.getByRole("checkbox", { name: "Humidity", exact: true })).not.toBeChecked();
});

test("grouped view switches to G3 server groups at 500+ anomalies", async ({ page }) => {
  // Every row scored → 600 anomalies, above SERVER_GROUPING_THRESHOLD.
  const rows = makeRows(600, 1);
  await page.route("**/api/bff/readings/recent**", (route) =>
    route.fulfill({ json: mockRecent(rows) }),
  );
  await page.route("**/api/bff/anomalies/enriched**", (route) =>
    route.fulfill({ json: { rows: [], count: 0, anomaly_count: 600 } }),
  );
  // Cheap count fetch (max_points=1) — tells GroupedAnomalies to take the
  // server path without waiting for the slow G4 enriched response.
  await page.route("**/api/bff/readings/anomalies-in-window**", (route) =>
    route.fulfill({ json: { rows: [], anomaly_count: 600, total_count: 600 } }),
  );
  let requestedGroupBy: string | null = null;
  await page.route("**/api/bff/anomalies/groups**", (route) => {
    requestedGroupBy = new URL(route.request().url()).searchParams.get("group_by");
    return route.fulfill({
      json: {
        groups: [
          {
            key: requestedGroupBy === "type" ? "spike_fault" : "2026-06-01",
            count: 600,
            top_score: 0.9,
            sample_ids: [rows[0].timestamp],
            samples: [
              {
                timestamp: rows[0].timestamp,
                anomaly_score: 0.9,
                affected_sensors: ["temperature"],
                reasoning: "Server-side sample reasoning",
                values: { temperature: 35.2 },
              },
            ],
          },
        ],
        group_by: requestedGroupBy,
        anomaly_count: 600,
      },
    });
  });

  await page.goto("/anomalies");
  await page.getByRole("tab", { name: "Table view" }).click();
  // Table view opens on merged Episodes; these assertions cover the
  // grouped sub-view, which is now one click away.
  await page.getByRole("button", { name: "Grouped" }).click();

  const serverGrouped = page.getByTestId("server-grouped");
  await expect(serverGrouped).toBeVisible();
  await expect(serverGrouped.getByText(/grouped server-side/)).toBeVisible();
  await expect(serverGrouped.getByText(/600 record/)).toBeVisible();

  await serverGrouped.getByRole("button", { name: "Fault type" }).click();
  await expect(serverGrouped.getByText("Spike fault")).toBeVisible();
  expect(requestedGroupBy).toBe("type");
});

test("grouped view counts exact G2 flagged rows, not downsampled chart rows", async ({ page }) => {
  // Chart payload carries only 2 scored rows (downsampling artifact) …
  const rows = makeRows(48, 24);
  await page.route("**/api/bff/readings/recent**", (route) =>
    route.fulfill({ json: mockRecent(rows) }),
  );
  await page.route("**/api/bff/anomalies/enriched**", (route) =>
    route.fulfill({ json: { rows: [], count: 0, anomaly_count: 5 } }),
  );
  // … but the window truly holds 5 flagged rows across 3 dates (G2).
  const flaggedRows = [0, 1, 25, 26, 50].map((hour) => ({
    timestamp: isoAtHour(hour),
    temperature: 30,
    anomaly_score: 0.9,
  }));
  await page.route("**/api/bff/readings/anomalies-in-window**", (route) =>
    route.fulfill({ json: { rows: flaggedRows, anomaly_count: 5, total_count: 48 } }),
  );

  await page.goto("/anomalies");
  await page.getByRole("tab", { name: "Table view" }).click();
  // Table view opens on merged Episodes; these assertions cover the
  // grouped sub-view, which is now one click away.
  await page.getByRole("button", { name: "Grouped" }).click();
  await expect(page.getByText("5 anomalies · 3 groups")).toBeVisible();
});

test("table view sensors cell never renders empty while enrichment is in flight", async ({
  page,
}) => {
  // Client path (2 < 500): flagged rows load quickly; enrichment is held in
  // flight so the component must show a loading skeleton, not empty text.
  const rows = makeRows(48, 24); // 2 anomalies from chart
  await page.route("**/api/bff/readings/recent**", (route) =>
    route.fulfill({ json: mockRecent(rows) }),
  );

  // Hold the enriched endpoint in-flight for the duration of the assertions.
  let resolveEnriched = () => {};
  await page.route("**/api/bff/anomalies/enriched**", async (route) => {
    await new Promise<void>((resolve) => {
      resolveEnriched = resolve;
    });
    await route.fulfill({ json: { rows: [], count: 0, anomaly_count: 2 } });
  });

  // Count + full flagged rows (client path; count=2 < 500).
  const flaggedRows = [isoAtHour(0), isoAtHour(24)].map((timestamp) => ({
    timestamp,
    temperature: 30,
    anomaly_score: 0.9,
  }));
  await page.route("**/api/bff/readings/anomalies-in-window**", (route) =>
    route.fulfill({ json: { rows: flaggedRows, anomaly_count: 2, total_count: 48 } }),
  );

  await page.goto("/anomalies");
  await page.getByRole("tab", { name: "Table view" }).click();
  // Table view opens on merged Episodes; these assertions cover the
  // grouped sub-view, which is now one click away.
  await page.getByRole("button", { name: "Grouped" }).click();

  // Wait for at least one grouped row to appear (flagged data is available).
  await expect(page.getByTestId("grouped-anomaly-row").first()).toBeVisible();

  // Enrichment is still in flight — sensors cell must NOT be blank.
  // The fix renders an animate-pulse skeleton (aria-hidden) inside the span.
  const sensorsCell = page.getByTestId("grouped-anomaly-sensors").first();
  await expect(sensorsCell.locator('[aria-hidden="true"]')).toBeVisible();

  // Reasoning cell likewise must show a loading skeleton.
  const reasoningCell = page.getByTestId("grouped-anomaly-reasoning").first();
  await expect(reasoningCell.locator('[aria-hidden="true"]')).toBeVisible();

  // Unblock the enriched request so Playwright can clean up the route handler.
  resolveEnriched();
});

test("large readings table paginates instead of capping rows", async ({ page }) => {
  const rows = makeRows(600, 100);
  await page.route("**/api/bff/readings/recent**", (route) =>
    route.fulfill({ json: mockRecent(rows) }),
  );

  await page.goto("/monitoring");
  await expect(page.getByText("Readings (600 rows, newest first)")).toBeVisible();
  await expect(page.getByTestId("table-pagination")).toBeVisible();
  await expect(page.getByTestId("table-pagination-page")).toContainText("1");
});

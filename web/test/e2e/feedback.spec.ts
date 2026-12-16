import { expect, type Request, test } from "@playwright/test";

/** P5 Operator Feedback — review queue (ADR-040), optimistic verdict + rollback, BFF mocked. */

/** The e2e session's email (global-setup.ts): verdicts send it as operator_id. */
const OPERATOR_ID = "e2e@ai-agronomist.test";

const QUEUE_ROUTE = "**/api/bff/feedback/review-queue**";

const INCIDENTS = [
  {
    kind: "incident",
    id: "inc-1",
    tenant_id: "tenant_1",
    greenhouse_id: "greenhouse_1",
    detected_at: "2026-07-10T08:00:00Z",
    anomaly_score: 0.91,
    fault_type: "spike_fault",
    root_cause: "Fan failure",
    root_cause_details: {
      pattern_type: "spike",
      affected_sensors: ["temperature"],
      hint_summary: "Unexpected temperature spike detected",
    },
  },
  {
    kind: "incident",
    id: "inc-2",
    tenant_id: "tenant_1",
    greenhouse_id: "greenhouse_1",
    detected_at: "2026-07-10T09:00:00Z",
    anomaly_score: 0.35,
    fault_type: "calibration_drift",
    root_cause_details: { affected_sensors: ["humidity"] },
  },
];

const EPISODE = {
  kind: "episode",
  id: "ep-7",
  tenant_id: "tenant_1",
  greenhouse_id: "greenhouse_1",
  detected_at: "2026-07-09T06:00:00Z",
  end_ts: "2026-07-09T07:15:00Z",
  anomaly_score: null,
  fault_type: null,
  channel: "air_temperature",
  detector: "range_rule",
  severity: "warning",
  is_ongoing: false,
  explanation_status: "explained",
  likely_cause_label: "Vent stuck closed",
  explanation_confidence: "high",
};

function queue(items: readonly unknown[], openCount = items.length) {
  return { items, open_count: openCount };
}

const VERDICT_OK = {
  status: "recorded",
  incident_id: "inc-1",
  learning_triggered: false,
  high_quality_feedback_count: 3,
  progress_to_retrain: "3/10",
};

const EPISODE_VERDICT_OK = {
  status: "recorded",
  episode_id: "ep-7",
  verdict: "false_positive",
  learning_triggered: false,
};

test.beforeEach(async ({ page }) => {
  await page.route("**/api/bff/feedback/learning-progress/**", (route) =>
    route.fulfill({
      json: {
        customer_id: "tenant_1",
        progress_percent: 30,
        samples_needed: 7,
        high_quality_count: 3,
        total_feedback: 5,
        last_retrain: null,
      },
    }),
  );
});

test("verdict removes the incident optimistically and reconciles", async ({ page }) => {
  let queueCalls = 0;
  await page.route(QUEUE_ROUTE, (route) => {
    queueCalls += 1;
    // After the verdict settles the refetch returns the shrunken queue.
    const items = queueCalls === 1 ? INCIDENTS : [INCIDENTS[1]];
    return route.fulfill({ json: queue(items) });
  });
  await page.route("**/api/bff/feedback/mark-anomaly", async (route) => {
    // Slow response: the optimistic removal must show BEFORE this resolves.
    await new Promise((resolve) => setTimeout(resolve, 700));
    return route.fulfill({ json: VERDICT_OK });
  });

  await page.goto("/feedback");
  await expect(page.getByTestId("incident-inc-1")).toBeVisible();
  await expect(page.getByTestId("learning-progress")).toBeVisible();

  await page.getByTestId("label-inc-1").click();
  const submitTime = Date.now();
  await page.getByTestId("verdict-submit").click();

  // Optimistic: gone well before the 700 ms server response.
  await expect(page.getByTestId("incident-inc-1")).toBeHidden();
  expect(Date.now() - submitTime).toBeLessThan(700);

  // Reconcile: server result banner appears after the response lands.
  await expect(page.getByTestId("verdict-result")).toContainText("recorded");
  await expect(page.getByTestId("incident-inc-2")).toBeVisible();
});

test("failed verdict rolls the incident back into the queue", async ({ page }) => {
  await page.route(QUEUE_ROUTE, (route) => route.fulfill({ json: queue(INCIDENTS) }));
  await page.route("**/api/bff/feedback/mark-anomaly", (route) =>
    route.fulfill({ status: 500, json: { detail: "learner unavailable" } }),
  );

  await page.goto("/feedback");
  await page.getByTestId("label-inc-1").click();
  await page.getByTestId("verdict-submit").click();

  await expect(page.getByText(/rolled back/)).toBeVisible();
  await expect(page.getByTestId("incident-inc-1")).toBeVisible();
});

test("empty queue shows the explicit empty state", async ({ page }) => {
  await page.route(QUEUE_ROUTE, (route) => route.fulfill({ json: queue([]) }));
  await page.goto("/feedback");
  await expect(page.getByText(/No open incidents/)).toBeVisible();
});

test("episode verdict posts to episode-verdict and removes the episode optimistically", async ({
  page,
}) => {
  let queueCalls = 0;
  await page.route(QUEUE_ROUTE, (route) => {
    queueCalls += 1;
    const items = queueCalls === 1 ? [INCIDENTS[0], EPISODE] : [INCIDENTS[0]];
    return route.fulfill({ json: queue(items) });
  });
  const markAnomalyRequests: Request[] = [];
  await page.route("**/api/bff/feedback/mark-anomaly", (route) => {
    markAnomalyRequests.push(route.request());
    return route.fulfill({ json: VERDICT_OK });
  });
  let episodeBody: Record<string, unknown> | null = null;
  await page.route("**/api/bff/feedback/episode-verdict", async (route) => {
    episodeBody = route.request().postDataJSON() as Record<string, unknown>;
    // Slow response: the optimistic removal must show BEFORE this resolves.
    await new Promise((resolve) => setTimeout(resolve, 700));
    return route.fulfill({ json: EPISODE_VERDICT_OK });
  });

  await page.goto("/feedback");
  const row = page.getByTestId("episode-ep-7");
  await expect(row).toBeVisible();
  await expect(page.getByTestId("incident-inc-1")).toBeVisible();
  // The LLM cause line from the queue item.
  await expect(row).toContainText("Vent stuck closed");

  await page.getByTestId("label-ep-7").click();
  // The operator id comes from the session, as on Sensors & coverage: no field to fill.
  await expect(page.getByLabel("Operator ID")).toHaveCount(0);
  await page.getByLabel("False positive").check();
  const submitTime = Date.now();
  await page.getByTestId("verdict-submit").click();

  // Optimistic: gone before the 700 ms server response.
  await expect(row).toBeHidden();
  expect(Date.now() - submitTime).toBeLessThan(700);

  await expect(page.getByTestId("verdict-result")).toContainText("do not count toward retraining");
  expect(episodeBody).not.toBeNull();
  expect(episodeBody).toMatchObject({ episode_id: "ep-7", verdict: "false_positive" });
  expect(episodeBody).not.toHaveProperty("is_true_anomaly");
  expect(episodeBody).toMatchObject({ operator_id: OPERATOR_ID });
  expect(markAnomalyRequests).toHaveLength(0);
  await expect(page.getByTestId("incident-inc-1")).toBeVisible();
});

test("failed episode verdict rolls the episode back", async ({ page }) => {
  await page.route(QUEUE_ROUTE, (route) => route.fulfill({ json: queue([EPISODE]) }));
  await page.route("**/api/bff/feedback/episode-verdict", (route) =>
    route.fulfill({ status: 500, json: { detail: "verdict store unavailable" } }),
  );

  await page.goto("/feedback");
  await page.getByTestId("label-ep-7").click();
  await page.getByTestId("verdict-submit").click();

  await expect(page.getByText(/rolled back: verdict store unavailable/)).toBeVisible();
  await expect(page.getByTestId("episode-ep-7")).toBeVisible();
});

test("shows the open total when the queue is capped", async ({ page }) => {
  await page.route(QUEUE_ROUTE, (route) =>
    route.fulfill({ json: queue([INCIDENTS[0], EPISODE], 5) }),
  );
  await page.goto("/feedback");
  await expect(page.getByTestId("episode-ep-7")).toBeVisible();
  await expect(page.getByText("Showing 2 of 5 open")).toBeVisible();
});

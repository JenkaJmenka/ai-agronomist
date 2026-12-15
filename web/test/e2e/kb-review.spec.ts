import { expect, type Page, type Route, test } from "@playwright/test";

/**
 * KB-6 — knowledge-base review page (ADR-066 sections 15.3, 15.6, 16).
 * Every call to the guarded review BFF route is mocked here.
 */

const KB_ROUTE = "**/api/bff/kb/review/**";

function chunk(overrides: Record<string, unknown> = {}) {
  return {
    id: 11,
    chunk_id: "fault_patterns/flat-humidity#rest-at-limit",
    scope: "shared",
    greenhouse_id: null,
    collection: "fault_patterns",
    title: "A flat humidity reading at the physical limit",
    source: "Wageningen, Greenhouse Horticulture, ch. 4, p. 112",
    licence: "unknown",
    licence_status: "unchecked",
    text_origin: "verbatim",
    language: "en",
    crop: "tomato",
    stage: "",
    detector: "flatline",
    sensor_type: "relative_humidity",
    version: 1,
    review_status: "unreviewed",
    reviewed_by: null,
    review_date: null,
    stale_review: false,
    text_hash: "hash-of-11-as-displayed",
    updated_at: "2026-12-14T10:00:00Z",
    body: "A reading stuck at 100 % for hours.\nCheck the sensor before the climate.",
    ...overrides,
  };
}

const UNCHECKED = chunk();
const CHECKED = chunk({
  id: 12,
  chunk_id: "crop_climate/tomato#night-temperature",
  collection: "crop_climate",
  title: "Night temperature for tomato",
  source: "Own text, agronomy team, 2026",
  licence: "own",
  licence_status: "checked",
  text_origin: "own",
  text_hash: "hash-of-12",
  body: "Keep the night temperature above 16 °C.",
});
const STALE = chunk({
  id: 13,
  chunk_id: "alert_playbooks/co2#high",
  collection: "alert_playbooks",
  title: "High CO2 playbook",
  scope: "site",
  greenhouse_id: "gh_A",
  stale_review: true,
  text_hash: "hash-of-13",
});

function summary(row: Record<string, unknown>) {
  const { body: _body, ...rest } = row;
  return rest;
}

interface Recorded {
  listQueries: URLSearchParams[];
  chunkGets: string[];
  posts: { path: string; body: Record<string, unknown> }[];
}

interface MockOptions {
  listStatus?: number;
  list?: Record<string, unknown>[];
  total?: number;
  chunks?: Record<string, Record<string, unknown>>;
  decision?: (route: Route, body: Record<string, unknown>) => Promise<void>;
}

async function mockKb(page: Page, options: MockOptions = {}): Promise<Recorded> {
  const recorded: Recorded = { listQueries: [], chunkGets: [], posts: [] };
  const rows = options.list ?? [UNCHECKED, CHECKED, STALE];
  const byId: Record<string, Record<string, unknown>> = options.chunks ?? {
    "11": UNCHECKED,
    "12": CHECKED,
    "13": STALE,
  };

  await page.route(KB_ROUTE, async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname.replace("/api/bff/kb/review", "");

    if (request.method() === "GET" && path === "/chunks") {
      recorded.listQueries.push(url.searchParams);
      if (options.listStatus && options.listStatus !== 200) {
        return route.fulfill({ status: options.listStatus, json: { detail: "Forbidden" } });
      }
      return route.fulfill({
        json: { items: rows.map(summary), total: options.total ?? rows.length },
      });
    }

    const decisionMatch = path.match(/^\/chunks\/([^/]+)\/decision$/);
    if (request.method() === "POST" && decisionMatch) {
      const body = request.postDataJSON() as Record<string, unknown>;
      recorded.posts.push({ path: url.pathname, body });
      if (options.decision) return options.decision(route, body);
      const current = byId[decisionMatch[1] ?? ""] ?? UNCHECKED;
      const approved = body.decision === "approve";
      return route.fulfill({
        json: {
          chunk: {
            ...current,
            review_status: approved ? "reviewed" : "rejected",
            reviewed_by: "e2e@ai-agronomist.test",
            review_date: "2026-12-15",
          },
          event: {
            action: body.decision,
            previous_status: "unreviewed",
            new_status: approved ? "reviewed" : "rejected",
            reviewer_id: "e2e@ai-agronomist.test",
            text_hash: body.text_hash,
            note: body.note,
            created_at: "2026-12-15T12:00:00Z",
          },
        },
      });
    }

    const chunkMatch = path.match(/^\/chunks\/([^/]+)$/);
    if (request.method() === "GET" && chunkMatch) {
      const id = chunkMatch[1] ?? "";
      recorded.chunkGets.push(id);
      const found = byId[id];
      if (!found) return route.fulfill({ status: 404, json: { detail: "Not found" } });
      return route.fulfill({ json: { chunk: found, history: [] } });
    }

    return route.fulfill({ status: 500, json: { detail: `unmocked ${path}` } });
  });

  return recorded;
}

test("lists unreviewed chunks by default and filters by collection and status", async ({
  page,
}) => {
  const recorded = await mockKb(page);
  await page.goto("/kb-review");

  await expect(page.getByTestId("kb-chunk-11")).toBeVisible();
  await expect(page.getByTestId("kb-chunk-11")).toContainText("Licence not checked");
  await expect(page.getByTestId("kb-chunk-11")).toContainText("shared");
  await expect(page.getByTestId("kb-chunk-13")).toContainText("Text changed after review");
  await expect(page.getByTestId("kb-chunk-13")).toContainText("gh_A");
  await expect(page.getByTestId("kb-chunk-12")).not.toContainText("Licence not checked");
  await expect(page.getByTestId("kb-no-selection")).toHaveText("Select a chunk to read it.");

  const first = recorded.listQueries[0];
  expect(first?.get("status")).toBe("unreviewed");
  expect(first?.get("tenant_id")).toBe("tenant_1");
  expect(first?.has("collection")).toBe(false);

  await page.getByTestId("kb-filter-collection").selectOption("fault_patterns");
  await page.getByTestId("kb-filter-status").selectOption("reviewed");

  await expect
    .poll(() => {
      const last = recorded.listQueries.at(-1);
      return `${last?.get("collection")}|${last?.get("status")}`;
    })
    .toBe("fault_patterns|reviewed");
  await expect(page).toHaveURL(/collection=fault_patterns/);
  await expect(page).toHaveURL(/status=reviewed/);
});

test("shows source, licence status and the licence warning for an unchecked chunk", async ({
  page,
}) => {
  await mockKb(page);
  await page.goto("/kb-review");

  await page.getByTestId("kb-chunk-11").getByRole("button").click();
  const detail = page.getByTestId("kb-chunk-detail");
  await expect(detail).toBeVisible();
  await expect(page.getByTestId("kb-chunk-source")).toHaveText(
    "Wageningen, Greenhouse Horticulture, ch. 4, p. 112",
  );
  await expect(page.getByTestId("kb-chunk-licence")).toHaveText("unknown");
  await expect(page.getByTestId("kb-chunk-licence-status")).toHaveText("unchecked");
  await expect(page.getByTestId("kb-licence-warning")).toContainText(
    "Licence not checked. Not for customer use.",
  );
  await expect(page.getByTestId("kb-chunk-stage")).toHaveText("any");
  await expect(page.getByTestId("kb-history-empty")).toHaveText("No decisions yet");

  await page.getByTestId("kb-chunk-12").getByRole("button").click();
  await expect(page.getByTestId("kb-chunk-source")).toHaveText("Own text, agronomy team, 2026");
  await expect(page.getByTestId("kb-chunk-licence-status")).toHaveText("checked");
  await expect(page.getByTestId("kb-licence-warning")).toHaveCount(0);
});

test("approve is two-step and posts the displayed text_hash", async ({ page }) => {
  const recorded = await mockKb(page);
  await page.goto("/kb-review?chunk=11");
  await expect(page.getByTestId("kb-chunk-detail")).toBeVisible();

  await page.getByTestId("kb-approve-trigger").click();
  await expect(page.getByTestId("kb-approve-confirm")).toBeVisible();
  // Give a wrongly wired first click time to reach the network.
  await page.waitForTimeout(300);
  expect(recorded.posts).toHaveLength(0);

  await page.getByTestId("kb-approve-confirm").click();
  await expect(page.getByTestId("kb-decision-result")).toBeVisible();
  await expect(page.getByTestId("kb-decision-result")).toContainText("Approved");

  expect(recorded.posts).toHaveLength(1);
  const post = recorded.posts[0];
  expect(post?.path).toBe("/api/bff/kb/review/chunks/11/decision");
  expect(post?.body.decision).toBe("approve");
  expect(post?.body.tenant_id).toBe("tenant_1");
  expect(post?.body.text_hash).toBe(UNCHECKED.text_hash);
  expect(post?.body.note).toBeNull();
});

test("reject needs a reason", async ({ page }) => {
  const recorded = await mockKb(page);
  await page.goto("/kb-review?chunk=11");
  await expect(page.getByTestId("kb-chunk-detail")).toBeVisible();

  // Blank reason: the reject action cannot be armed, so no confirm step exists.
  await expect(page.getByTestId("kb-reject-trigger")).toBeDisabled();
  await page.getByTestId("kb-reject-reason").fill("   ");
  await expect(page.getByTestId("kb-reject-trigger")).toBeDisabled();
  await expect(page.getByTestId("kb-reject-confirm")).toHaveCount(0);

  // Armed, then the reason is cleared: the confirm step goes away again.
  await page.getByTestId("kb-reject-reason").fill("x");
  await page.getByTestId("kb-reject-trigger").click();
  await expect(page.getByTestId("kb-reject-confirm")).toBeVisible();
  await page.getByTestId("kb-reject-reason").fill("");
  await expect(page.getByTestId("kb-reject-confirm")).toHaveCount(0);
  await expect(page.getByTestId("kb-reject-trigger")).toBeDisabled();
  expect(recorded.posts).toHaveLength(0);

  await page.getByTestId("kb-reject-reason").fill("The unit is wrong: % RH, not g/m3.");
  await page.getByTestId("kb-reject-trigger").click();
  await page.getByTestId("kb-reject-confirm").click();
  await expect(page.getByTestId("kb-decision-result")).toContainText("Rejected");

  expect(recorded.posts).toHaveLength(1);
  expect(recorded.posts[0]?.body.decision).toBe("reject");
  expect(recorded.posts[0]?.body.note).toBe("The unit is wrong: % RH, not g/m3.");
  expect(recorded.posts[0]?.body.text_hash).toBe(UNCHECKED.text_hash);
});

test("text_changed is shown and nothing is retried", async ({ page }) => {
  const recorded = await mockKb(page, {
    decision: (route) =>
      route.fulfill({
        status: 409,
        json: { detail: { reason: "text_changed", message: "text_hash mismatch" } },
      }),
  });
  await page.goto("/kb-review?chunk=11");
  await expect(page.getByTestId("kb-chunk-detail")).toBeVisible();
  await expect.poll(() => recorded.chunkGets.length).toBe(1);

  await page.getByTestId("kb-approve-trigger").click();
  await page.getByTestId("kb-approve-confirm").click();

  await expect(page.getByTestId("kb-decision-error")).toHaveText(
    "The text changed since you opened it. Nothing was recorded. Read it again.",
  );
  await expect.poll(() => recorded.chunkGets.length).toBe(2);
  // Leave room for an automatic retry to show up before counting.
  await page.waitForTimeout(800);
  expect(recorded.posts).toHaveLength(1);
  expect(recorded.chunkGets).toHaveLength(2);
  await expect(page.getByTestId("kb-decision-result")).toHaveCount(0);
});

test("a non-reviewer sees the role sentence and no chunk text", async ({ page }) => {
  const recorded = await mockKb(page, { listStatus: 403 });
  // Even with a chunk in the URL, nothing of it is shown.
  await page.goto("/kb-review?chunk=11");

  await expect(page.getByTestId("kb-not-reviewer")).toHaveText(
    "This page is for knowledge-base reviewers. Your account does not have that role.",
  );
  expect(recorded.listQueries.length).toBeGreaterThan(0);
  await expect(page.getByTestId("kb-chunk-detail")).toHaveCount(0);
  await expect(page.locator('[data-testid^="kb-chunk-"]')).toHaveCount(0);
  await expect(page.getByText(UNCHECKED.body.split("\n")[0] ?? "")).toHaveCount(0);
});

test("reload reproduces the open chunk and the filters", async ({ page }) => {
  const recorded = await mockKb(page);
  await page.goto("/kb-review");
  await expect(page.getByTestId("kb-chunk-12")).toBeVisible();

  await page.getByTestId("kb-filter-collection").selectOption("crop_climate");
  await page.getByTestId("kb-filter-licence").selectOption("checked");
  await page.getByTestId("kb-chunk-12").getByRole("button").click();
  await expect(page.getByTestId("kb-chunk-detail")).toContainText("Night temperature for tomato");
  await expect(page).toHaveURL(/chunk=12/);

  await page.reload();

  await expect(page.getByTestId("kb-chunk-detail")).toContainText("Night temperature for tomato");
  await expect(page.getByTestId("kb-filter-collection")).toHaveValue("crop_climate");
  await expect(page.getByTestId("kb-filter-licence")).toHaveValue("checked");
  await expect(page.getByTestId("kb-filter-status")).toHaveValue("unreviewed");
  const last = recorded.listQueries.at(-1);
  expect(last?.get("collection")).toBe("crop_climate");
  expect(last?.get("licence_status")).toBe("checked");
  expect(last?.get("status")).toBe("unreviewed");
});

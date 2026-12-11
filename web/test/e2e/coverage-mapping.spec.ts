import { expect, type Page, type Request, test } from "@playwright/test";

/** Coverage page, AI role suggestions (ADR-041 §5.1, §5.6). Every /api/bff/** call is mocked. */

const CHANNELS = [
  {
    channel_key: "Kas_1_Temp",
    role: "indoor_sensor",
    quantity: "air_temperature",
    unit: "°C",
    location: "compartment:1",
    declared_by: "adapter",
    status: "measured",
    last_seen: "2026-12-10T08:00:00Z",
  },
  {
    channel_key: "Weather_Wind",
    role: "exogenous_weather",
    quantity: "wind_speed",
    unit: "m/s",
    location: "meteo",
    declared_by: "operator",
    status: "measured",
    last_seen: "2026-12-10T08:00:00Z",
  },
  {
    channel_key: "Zone_extra",
    role: "unclassified",
    quantity: null,
    unit: null,
    location: null,
    declared_by: "adapter",
    status: "unclassified",
    last_seen: "2026-12-10T08:00:00Z",
  },
  {
    channel_key: "Box_7",
    role: "unclassified",
    quantity: null,
    unit: null,
    location: null,
    declared_by: "adapter",
    status: "unclassified",
    last_seen: "2026-12-10T08:00:00Z",
  },
];

const VOCABULARY = {
  roles: ["indoor_sensor", "exogenous_weather", "derived", "gas", "unclassified"],
  roles_without_quantity: ["exogenous_weather", "derived", "unclassified"],
  quantities: [
    { quantity: "air_temperature", roles: ["indoor_sensor", "exogenous_weather"], units: ["°C"] },
    { quantity: "relative_humidity", roles: ["indoor_sensor", "exogenous_weather"], units: ["%"] },
    { quantity: "wind_speed", roles: ["exogenous_weather"], units: ["km/h", "m/s"] },
  ],
  location_pattern: "(?:compartment|circuit):[A-Za-z0-9_-]{1,32}|meteo",
};

type Json = Record<string, unknown>;

/** Pack order of the done run: ev1 Box_7, ev2 Zone_extra (targets), ev3 Weather_Wind, ev4 Kas_1_Temp. */
function proposals(): Json[] {
  return [
    {
      id: 11,
      run_id: "run-2",
      channel_key: "Zone_extra",
      status: "proposed",
      role: "indoor_sensor",
      quantity: "air_temperature",
      unit: "°C",
      location: "compartment:2",
      confidence: "high",
      evidence_refs: ["ev2", "ev3", "ev20"],
      unknown_reason: null,
    },
    {
      id: 12,
      run_id: "run-2",
      channel_key: "Box_7",
      status: "unknown",
      role: null,
      quantity: null,
      unit: null,
      location: null,
      confidence: null,
      evidence_refs: ["ev1"],
      unknown_reason: "The key is opaque and the statistics are not decisive.",
    },
  ];
}

function run(id: string, status: string, props: Json[] = []): Json {
  return {
    id,
    status,
    created_at: "2026-12-10T09:00:00Z",
    updated_at: "2026-12-10T09:00:00Z",
    requested_by: "op-anna",
    channel_keys: ["Box_7", "Zone_extra"],
    unknown_reason: null,
    error: null,
    proposals: props,
  };
}

interface State {
  enabled: boolean;
  runs: Json[];
  runGets: number;
  channelGets: number;
  readonly posts: Json[];
  readonly decisions: { url: string; body: Json }[];
  readonly declarations: Json[];
  postReply?: { status: number; json: Json };
}

async function mockBff(page: Page, initial: Partial<State> = {}): Promise<State> {
  const state: State = {
    enabled: true,
    runs: [],
    runGets: 0,
    channelGets: 0,
    posts: [],
    decisions: [],
    declarations: [],
    ...initial,
  };
  // Catch-all first: Playwright matches the most recently registered route first.
  await page.route("**/api/bff/**", (route) =>
    route.fulfill({ status: 404, json: { detail: "not mocked" } }),
  );
  await page.route("**/api/bff/greenhouses/*/channels?**", (route) => {
    state.channelGets += 1;
    return route.fulfill({ json: { channels: CHANNELS } });
  });
  await page.route("**/api/bff/greenhouses/*/detectors?**", (route) =>
    route.fulfill({ json: { detectors: [] } }),
  );
  await page.route("**/api/bff/greenhouses/*/channels/vocabulary", (route) =>
    route.fulfill({ json: VOCABULARY }),
  );
  await page.route("**/api/bff/greenhouses/*/channels/declaration", (route) => {
    state.declarations.push(route.request().postDataJSON() as Json);
    return route.fulfill({ json: CHANNELS[2] });
  });
  await page.route("**/api/bff/greenhouses/*/channel-mapping/runs**", (route) => {
    const req = route.request();
    if (req.method() === "POST") {
      state.posts.push(req.postDataJSON() as Json);
      if (state.postReply) return route.fulfill(state.postReply);
      const created = run("run-3", "pending");
      state.runs = [created, ...state.runs];
      return route.fulfill({ status: 202, json: created });
    }
    state.runGets += 1;
    return route.fulfill({ json: { enabled: state.enabled, runs: state.runs } });
  });
  await page.route("**/api/bff/greenhouses/*/channel-mapping/proposals/*", (route) => {
    const req = route.request();
    const body = req.postDataJSON() as Json;
    state.decisions.push({ url: req.url(), body });
    const id = Number(req.url().split("/").pop());
    const status = body.decision === "confirm" ? "confirmed" : "rejected";
    let decided: Json = {};
    state.runs = state.runs.map((r) => ({
      ...r,
      proposals: (r.proposals as Json[]).map((p) => {
        if (p.id !== id) return p;
        decided = { ...p, status, decided_by: body.operator_id };
        return decided;
      }),
    }));
    return route.fulfill({ json: decided });
  });
  return state;
}

function isRunsGet(req: Request): boolean {
  return req.method() === "GET" && req.url().includes("/channel-mapping/runs");
}

/** Absence can only be shown within a window; a wrongly wired click sends at once. */
async function expectNoRequest(page: Page, count: () => number) {
  await page.waitForTimeout(300);
  expect(count()).toBe(0);
}

test("hidden when disabled", async ({ page }) => {
  const state = await mockBff(page, {
    enabled: false,
    runs: [run("run-2", "done", proposals())],
  });
  const runsAnswered = page.waitForResponse((res) => isRunsGet(res.request()));
  await page.goto("/coverage");
  await runsAnswered;
  await expect(page.getByTestId("channel-row-Zone_extra")).toBeVisible();
  // Give React a frame to render after the answer before asserting absence.
  await page.waitForTimeout(300);
  expect(state.runGets).toBeGreaterThan(0);
  await expect(page.getByTestId("mapping-section")).toHaveCount(0);
  await expect(page.getByText("AI role suggestions")).toHaveCount(0);
  await expect(page.getByText("Suggest roles (AI)")).toHaveCount(0);
});

test("start run needs two clicks and an operator id, then shows pending and polls", async ({
  page,
}) => {
  const state = await mockBff(page);
  await page.goto("/coverage");
  await expect(page.getByTestId("mapping-empty")).toBeVisible();
  await expect(page.getByTestId("mapping-egress")).toHaveText(
    "Sends channel names and summary statistics of this greenhouse to the AI provider. Nothing changes until you confirm.",
  );

  const trigger = page.getByTestId("mapping-start-trigger");
  await expect(trigger).toHaveText("Suggest roles (AI)");
  await expect(trigger).toBeDisabled();
  await page.getByTestId("mapping-operator").fill("op-anna");
  await expect(trigger).toBeEnabled();

  await trigger.click();
  await expect(page.getByTestId("mapping-start-confirm")).toBeVisible();
  await expectNoRequest(page, () => state.posts.length);

  await page.getByTestId("mapping-start-confirm").click();
  await expect(page.getByTestId("mapping-pending")).toHaveText("Working on suggestions…");
  expect(state.posts).toEqual([{ tenant_id: "tenant_1", operator_id: "op-anna" }]);
  await expect(page.getByTestId("mapping-start-trigger")).toBeDisabled();

  // Polls while pending: another GET arrives without any user action.
  const getsAtPending = state.runGets;
  await expect.poll(() => state.runGets, { timeout: 8_000 }).toBeGreaterThan(getsAtPending);

  // The worker finishes: the next poll shows the proposals and polling stops.
  state.runs = [run("run-3", "done", proposals())];
  await expect(page.getByTestId("proposal-11")).toBeVisible({ timeout: 8_000 });
  await expect(page.getByTestId("mapping-pending")).toHaveCount(0);
  const getsAtDone = state.runGets;
  await page.waitForTimeout(6_000);
  expect(state.runGets).toBe(getsAtDone);
});

test("proposals render with confidence chip and not-applied label", async ({ page }) => {
  await mockBff(page, { runs: [run("run-2", "done", proposals())] });
  await page.goto("/coverage");

  const card = page.getByTestId("proposal-11");
  await expect(card.getByTestId("proposal-channel")).toHaveText("Zone extra");
  await expect(card.getByTestId("proposal-not-applied")).toHaveText("AI suggestion — not applied");
  const chip = card.getByTestId("proposal-confidence");
  await expect(chip).toHaveAttribute("data-level", "high");
  await expect(chip).toHaveText("high confidence");
  await expect(chip).not.toContainText("%");
  const descriptor = card.getByTestId("proposal-descriptor");
  await expect(descriptor).toContainText("indoor sensor");
  await expect(descriptor).toContainText("air temperature");
  await expect(descriptor).toContainText("°C");
  await expect(descriptor).toContainText("compartment:2");
  // ev2 → the target itself, ev3 → first context channel (weather first), ev20 → not in the pack.
  await expect(card.getByTestId("proposal-evidence-ref")).toHaveText([
    "Zone extra",
    ", Weather Wind",
    ", other channel",
  ]);
  await expect(page.getByTestId("proposal-12").getByTestId("proposal-confidence")).toHaveCount(0);
});

test("confirm sends decision confirm and refreshes the channel list", async ({ page }) => {
  const state = await mockBff(page, { runs: [run("run-2", "done", proposals())] });
  await page.goto("/coverage");

  await expect(page.getByTestId("proposal-confirm-11-trigger")).toBeDisabled();
  await page.getByTestId("mapping-operator").fill("op-ben");
  await page.getByTestId("proposal-confirm-11-trigger").click();
  await expectNoRequest(page, () => state.decisions.length);

  const getsBefore = state.channelGets;
  await page.getByTestId("proposal-confirm-11-confirm").click();
  await expect(page.getByTestId("proposal-11").getByTestId("proposal-decided")).toHaveText(
    "Confirmed",
  );
  expect(state.decisions).toHaveLength(1);
  expect(new URL(state.decisions[0].url).pathname).toBe(
    "/api/bff/greenhouses/gh_A/channel-mapping/proposals/11",
  );
  expect(state.decisions[0].body).toEqual({
    tenant_id: "tenant_1",
    operator_id: "op-ben",
    decision: "confirm",
    role: null,
    quantity: null,
    unit: null,
    location: null,
  });
  await expect.poll(() => state.channelGets).toBeGreaterThan(getsBefore);
  expect(state.declarations).toHaveLength(0);
});

test("edit and confirm sends the edited descriptor to the proposals endpoint, not to channels/declaration", async ({
  page,
}) => {
  const state = await mockBff(page, { runs: [run("run-2", "done", proposals())] });
  await page.goto("/coverage");

  await page.getByTestId("proposal-edit-11").click();
  const sheet = page.getByTestId("channel-edit-sheet");
  await expect(sheet.getByTestId("proposal-edit-form")).toBeVisible();
  await expect(sheet.getByTestId("edit-role")).toHaveValue("indoor_sensor");
  await expect(sheet.getByTestId("edit-quantity")).toHaveValue("air_temperature");
  await expect(sheet.getByTestId("edit-location")).toHaveValue("compartment:2");

  await sheet.getByTestId("edit-quantity").selectOption("relative_humidity");
  await sheet.getByTestId("edit-unit").selectOption("%");
  await sheet.getByTestId("edit-location").fill("compartment:5");
  await sheet.getByTestId("edit-operator").fill("op-cara");
  await sheet.getByTestId("proposal-save-trigger").click();
  await expectNoRequest(page, () => state.decisions.length + state.declarations.length);
  await sheet.getByTestId("proposal-save-confirm").click();

  await expect(page.getByTestId("channel-edit-sheet")).toHaveCount(0);
  expect(state.decisions).toHaveLength(1);
  expect(new URL(state.decisions[0].url).pathname).toBe(
    "/api/bff/greenhouses/gh_A/channel-mapping/proposals/11",
  );
  expect(state.decisions[0].body).toEqual({
    tenant_id: "tenant_1",
    operator_id: "op-cara",
    decision: "confirm",
    role: "indoor_sensor",
    quantity: "relative_humidity",
    unit: "%",
    location: "compartment:5",
  });
  expect(state.declarations).toHaveLength(0);
  await expect(page.getByTestId("proposal-11").getByTestId("proposal-decided")).toHaveText(
    "Confirmed",
  );
});

test("unknown proposal shows Cannot tell and no Confirm button", async ({ page }) => {
  await mockBff(page, { runs: [run("run-2", "done", proposals())] });
  await page.goto("/coverage");

  // Control: the proposed one does have a Confirm button under the same naming.
  await expect(page.getByTestId("proposal-confirm-11-trigger")).toBeVisible();

  const card = page.getByTestId("proposal-12");
  await expect(card.getByTestId("proposal-unknown")).toContainText("Cannot tell");
  await expect(card.getByTestId("proposal-unknown-reason")).toHaveText(
    "The key is opaque and the statistics are not decisive.",
  );
  await expect(card.getByTestId("proposal-confirm-12-trigger")).toHaveCount(0);
  await expect(card.getByRole("button", { name: "Confirm", exact: true })).toHaveCount(0);
  await expect(card.getByTestId("proposal-edit-12")).toHaveText("Set manually");
  await expect(card.getByTestId("proposal-reject-12-trigger")).toBeVisible();
  await expect(card.getByTestId("proposal-evidence-ref")).toHaveText(["Box 7"]);
});

test("daily_cap error shows a plain message", async ({ page }) => {
  const state = await mockBff(page, {
    postReply: { status: 429, json: { detail: "daily_cap" } },
  });
  await page.goto("/coverage");
  await page.getByTestId("mapping-operator").fill("op-anna");
  await page.getByTestId("mapping-start-trigger").click();
  await page.getByTestId("mapping-start-confirm").click();

  const error = page.getByTestId("mapping-start-error");
  await expect(error).toHaveText(
    "The daily limit of AI requests for your organisation is reached. Try again tomorrow.",
  );
  await expect(error).not.toContainText("daily_cap");
  expect(state.posts).toHaveLength(1);
  await expect(page.getByTestId("mapping-pending")).toHaveCount(0);
});

import { expect, type Page, test } from "@playwright/test";

/** Sensors & coverage page (ADR-041 §3.3): channel list, detectors, edit sheet. BFF mocked. */

/** The e2e session's email (global-setup.ts): committing actions send it as operator_id. */
const OPERATOR_ID = "e2e@ai-agronomist.test";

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
    updated_at: "2026-12-10T08:00:00Z",
  },
  {
    channel_key: "Kas_2_RH",
    role: "indoor_sensor",
    quantity: "relative_humidity",
    unit: "%",
    location: "compartment:2",
    declared_by: "adapter",
    status: "suspect",
    last_seen: "2026-12-01T08:00:00Z",
    updated_at: "2026-12-10T08:00:00Z",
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
    updated_at: "2026-12-10T08:00:00Z",
  },
  {
    // Sorts last by key: listed first only because it is unclassified.
    channel_key: "Zone_extra",
    role: "unclassified",
    quantity: null,
    unit: null,
    location: null,
    declared_by: "adapter",
    status: "unclassified",
    last_seen: "2026-12-10T08:00:00Z",
    updated_at: "2026-12-10T08:00:00Z",
  },
];

const DETECTORS = [
  {
    detector_id: "flatline",
    binding_key: "Kas_1_Temp",
    channels: ["Kas_1_Temp"],
    state: "shadow",
    state_reason: "calibrated:4w",
    alerting_enabled: false,
    muted: false,
    forced_off: false,
    updated_at: "2026-12-10T08:00:00Z",
  },
  {
    detector_id: "range",
    binding_key: "Kas_2_RH",
    channels: ["Kas_2_RH"],
    state: "alerting",
    state_reason: null,
    alerting_enabled: true,
    muted: false,
    forced_off: false,
    updated_at: "2026-12-10T08:00:00Z",
  },
  {
    // A second binding of the same kind: one mute covers both rows.
    detector_id: "range",
    binding_key: "Kas_1_Temp",
    channels: ["Kas_1_Temp"],
    state: "alerting",
    state_reason: null,
    alerting_enabled: true,
    muted: false,
    forced_off: false,
    updated_at: "2026-12-10T08:00:00Z",
  },
];

const VOCABULARY = {
  roles: ["indoor_sensor", "exogenous_weather", "derived", "gas", "unclassified"],
  roles_without_quantity: ["exogenous_weather", "derived", "unclassified"],
  quantities: [
    { quantity: "air_temperature", roles: ["indoor_sensor", "exogenous_weather"], units: ["°C"] },
    { quantity: "relative_humidity", roles: ["indoor_sensor", "exogenous_weather"], units: ["%"] },
    { quantity: "co2", roles: ["indoor_sensor"], units: ["ppm"] },
    { quantity: "wind_speed", roles: ["exogenous_weather"], units: ["km/h", "m/s"] },
    { quantity: "c2h4", roles: ["gas"], units: ["ppb", "ppm"] },
  ],
  location_pattern: "(?:compartment|circuit):[A-Za-z0-9_-]{1,32}|meteo",
};

interface Mocks {
  /** Bodies of every PUT …/channels/declaration that reached the mock, in order. */
  readonly puts: Record<string, unknown>[];
  /** PUTs counted when the browser issues them (before the route handler runs). */
  putsIssued: number;
  /** Number of GET …/channels calls. */
  channelGets: number;
  /** Bodies of every PUT …/detectors/{id}/mute, with the detector id from the URL. */
  readonly mutes: { detectorId: string; body: Record<string, unknown> }[];
  /** Mute PUTs counted when the browser issues them. */
  mutesIssued: number;
  /** Number of GET …/detectors calls. */
  detectorGets: number;
}

type PutReply = { status: number; json: unknown };

interface MockOptions {
  /** Fixed PUT reply; default echoes the saved row (descriptor + declared_by). */
  readonly put?: PutReply;
  readonly vocabularyStatus?: number;
  /** Fixed mute reply; default applies the mute to the mocked detector list and echoes it. */
  readonly mute?: PutReply;
  /** Serve every detector row as forced off by the server switch. */
  readonly forcedOff?: boolean;
  /** Serve the "range" kind as already muted. */
  readonly rangeMuted?: boolean;
}

/** What the API returns for a successful PUT: the channel row after the action. */
function echoRow(body: Record<string, unknown>): PutReply {
  const current = CHANNELS.find((c) => c.channel_key === body.channel_key) ?? CHANNELS[0];
  if (body.action !== "declare") return { status: 200, json: current };
  const { role, quantity, unit, location } = body;
  return {
    status: 200,
    json: { ...current, role, quantity, unit, location, declared_by: "operator" },
  };
}

async function mockBff(page: Page, options: MockOptions = {}): Promise<Mocks> {
  const mocks: Mocks = {
    puts: [],
    putsIssued: 0,
    channelGets: 0,
    mutes: [],
    mutesIssued: 0,
    detectorGets: 0,
  };
  // The server's mute state: one flag per detector kind, shared by all its bindings.
  const muted = new Set<string>(options.rangeMuted ? ["range"] : []);
  const detectorRows = () =>
    DETECTORS.map((d) => {
      const isMuted = muted.has(d.detector_id);
      const forcedOff = options.forcedOff ?? false;
      const enabledInCode = d.detector_id === "range";
      return {
        ...d,
        muted: isMuted,
        forced_off: forcedOff,
        alerting_enabled: enabledInCode && !isMuted && !forcedOff,
      };
    });
  page.on("request", (req) => {
    if (req.method() === "PUT" && req.url().includes("/channels/declaration")) {
      mocks.putsIssued += 1;
    }
    if (req.method() === "PUT" && req.url().includes("/mute")) {
      mocks.mutesIssued += 1;
    }
  });
  // Catch-all first: Playwright matches the most recently registered route first.
  await page.route("**/api/bff/**", (route) =>
    route.fulfill({ status: 404, json: { detail: "not mocked" } }),
  );
  await page.route("**/api/bff/greenhouses/*/channels?**", (route) => {
    mocks.channelGets += 1;
    return route.fulfill({
      json: { tenant_id: "tenant_1", greenhouse_id: "gh_A", channels: CHANNELS },
    });
  });
  await page.route("**/api/bff/greenhouses/*/detectors?**", (route) => {
    mocks.detectorGets += 1;
    return route.fulfill({
      json: { tenant_id: "tenant_1", greenhouse_id: "gh_A", detectors: detectorRows() },
    });
  });
  await page.route("**/api/bff/greenhouses/*/detectors/*/mute", (route) => {
    if (route.request().method() !== "PUT") return route.fulfill({ status: 405, json: {} });
    const detectorId = decodeURIComponent(
      new URL(route.request().url()).pathname.split("/").at(-2) ?? "",
    );
    const body = route.request().postDataJSON() as Record<string, unknown>;
    mocks.mutes.push({ detectorId, body });
    if (options.mute) return route.fulfill(options.mute);
    if (body.muted) muted.add(detectorId);
    else muted.delete(detectorId);
    const row = detectorRows().find((d) => d.detector_id === detectorId);
    return route.fulfill({
      json: {
        tenant_id: "tenant_1",
        greenhouse_id: "gh_A",
        detector_id: detectorId,
        muted: body.muted,
        muted_by: body.muted ? body.operator_id : null,
        muted_at: body.muted ? "2026-12-16T08:00:00Z" : null,
        forced_off: row?.forced_off ?? false,
        alerting_enabled: row?.alerting_enabled ?? false,
      },
    });
  });
  await page.route("**/api/bff/greenhouses/*/channels/vocabulary", (route) =>
    options.vocabularyStatus
      ? route.fulfill({ status: options.vocabularyStatus, json: { detail: "vocabulary down" } })
      : route.fulfill({ json: VOCABULARY }),
  );
  await page.route("**/api/bff/greenhouses/*/channels/declaration", (route) => {
    if (route.request().method() !== "PUT") return route.fulfill({ status: 405, json: {} });
    const body = route.request().postDataJSON() as Record<string, unknown>;
    mocks.puts.push(body);
    return route.fulfill(options.put ?? echoRow(body));
  });
  return mocks;
}

/**
 * Asserts that no PUT was issued. Absence can only be shown within a window:
 * a wrongly wired click fires fetch synchronously, and the browser reports the
 * request well inside this window, so the check fails on that wiring.
 */
async function expectNoPutIssued(page: Page, mocks: Mocks) {
  await page.waitForTimeout(300);
  expect(mocks.putsIssued).toBe(0);
  expect(mocks.puts).toHaveLength(0);
}

async function openSheet(page: Page, key: string) {
  await page.getByTestId(`channel-edit-${key}`).click();
  await expect(page.getByTestId("channel-edit-form")).toBeVisible();
}

test("lists channels with unclassified first and detectors", async ({ page }) => {
  await mockBff(page);
  await page.goto("/coverage");

  // A weather-station channel (meteo) and two compartments: the column shows.
  await expect(page.getByTestId("channels-table").getByRole("columnheader")).toContainText([
    "Location",
  ]);
  await expect(
    page.getByTestId("channel-row-Weather_Wind").getByTestId("channel-location"),
  ).toHaveText("meteo");

  const rows = page.locator('[data-testid^="channel-row-"]');
  await expect(rows).toHaveCount(4);
  await expect(rows.first()).toHaveAttribute("data-testid", "channel-row-Zone_extra");
  await expect(rows.first()).toContainText("Zone extra");
  await expect(rows.first()).toContainText("Not watched until it has a role");
  await expect(page.getByTestId("channel-row-Kas_1_Temp")).not.toContainText(
    "Not watched until it has a role",
  );
  await expect(page.getByTestId("channel-row-Kas_2_RH").getByTestId("channel-status")).toHaveText(
    "suspect",
  );
  await expect(
    page.getByTestId("channel-row-Weather_Wind").getByTestId("operator-badge"),
  ).toBeVisible();
  await expect(
    page.getByTestId("channel-row-Kas_1_Temp").getByTestId("operator-badge"),
  ).toHaveCount(0);

  const flatline = page.getByTestId("detector-row-flatline-Kas_1_Temp");
  await expect(flatline).toContainText("shadow");
  await expect(flatline).toContainText("calibrated:4w");
  await expect(flatline.getByTestId("detector-alerting")).toHaveText("Alerting off");
  await expect(
    page.getByTestId("detector-row-range-Kas_2_RH").getByTestId("detector-alerting"),
  ).toHaveText("Alerting on");
  await expect(page.getByTestId("faults-not-watched")).toHaveText(
    "Faults not watched: not available yet (needs the coverage API of ADR-016 P2).",
  );
});

test("declare posts the chosen descriptor after two-step confirm", async ({ page }) => {
  const mocks = await mockBff(page);
  await page.goto("/coverage");
  await openSheet(page, "Zone_extra");

  await page.getByTestId("edit-role").selectOption("indoor_sensor");
  await page.getByTestId("edit-quantity").selectOption("air_temperature");
  await page.getByTestId("edit-unit").selectOption("°C");
  await page.getByTestId("edit-location").fill("compartment:3");

  const getsBefore = mocks.channelGets;
  await page.getByTestId("action-declare-trigger").click();
  await expect(page.getByTestId("action-declare-confirm")).toBeVisible();
  await expectNoPutIssued(page, mocks);

  const putSent = page.waitForRequest(
    (req) => req.method() === "PUT" && req.url().includes("/channels/declaration"),
  );
  await page.getByTestId("action-declare-confirm").click();
  const req = await putSent;
  expect(req.url()).toContain("/api/bff/greenhouses/gh_A/channels/declaration");

  await expect(page.getByTestId("declaration-saved")).toHaveText(
    "Saved. The per-site checks use it from their next run; today's upload rules do not change.",
  );
  expect(mocks.puts).toEqual([
    {
      tenant_id: "tenant_1",
      channel_key: "Zone_extra",
      operator_id: OPERATOR_ID,
      action: "declare",
      role: "indoor_sensor",
      quantity: "air_temperature",
      unit: "°C",
      location: "compartment:3",
    },
  ]);
  // The channel list is invalidated and refetched.
  await expect.poll(() => mocks.channelGets).toBeGreaterThan(getsBefore);
});

test("reset is shown only for operator rows and posts action reset", async ({ page }) => {
  const mocks = await mockBff(page);
  await page.goto("/coverage");

  await openSheet(page, "Kas_1_Temp");
  await expect(page.getByTestId("action-declare-trigger")).toBeVisible();
  await expect(page.getByTestId("action-reset-trigger")).toHaveCount(0);
  // The operator id comes from the session: no field to fill.
  await expect(page.getByTestId("edit-operator")).toHaveCount(0);

  await openSheet(page, "Weather_Wind");
  await expect(page.getByTestId("channel-edit-sheet")).toContainText("Weather Wind");
  await page.getByTestId("action-reset-trigger").click();
  await expectNoPutIssued(page, mocks);
  await page.getByTestId("action-reset-confirm").click();

  await expect(page.getByTestId("declaration-saved")).toBeVisible();
  expect(mocks.puts).toEqual([
    {
      tenant_id: "tenant_1",
      channel_key: "Weather_Wind",
      operator_id: OPERATOR_ID,
      action: "reset",
      role: null,
      quantity: null,
      unit: null,
      location: null,
    },
  ]);
});

test("confirm removal only for suspect channels", async ({ page }) => {
  const mocks = await mockBff(page);
  await page.goto("/coverage");

  for (const key of ["Kas_1_Temp", "Weather_Wind", "Zone_extra"]) {
    await openSheet(page, key);
    await expect(page.getByTestId("action-declare-trigger")).toBeVisible();
    await expect(page.getByTestId("action-confirm-absent-trigger")).toHaveCount(0);
  }

  await openSheet(page, "Kas_2_RH");
  await expect(page.getByTestId("action-confirm-absent-trigger")).toHaveText(
    "Confirm sensor removed",
  );
  await page.getByTestId("action-confirm-absent-trigger").click();
  await expectNoPutIssued(page, mocks);
  await page.getByTestId("action-confirm-absent-confirm").click();

  await expect(page.getByTestId("declaration-saved")).toBeVisible();
  expect(mocks.puts).toHaveLength(1);
  expect(mocks.puts[0]).toMatchObject({
    channel_key: "Kas_2_RH",
    operator_id: OPERATOR_ID,
    action: "confirm_absent",
    role: null,
  });
});

test("server 422 shows its detail", async ({ page }) => {
  const mocks = await mockBff(page, {
    put: { status: 422, json: { detail: "invalid_descriptor:quantity" } },
  });
  await page.goto("/coverage");
  await openSheet(page, "Kas_1_Temp");
  await page.getByTestId("action-declare-trigger").click();
  await page.getByTestId("action-declare-confirm").click();

  await expect(page.getByTestId("declaration-error")).toHaveText("invalid_descriptor:quantity");
  await expect(page.getByTestId("declaration-saved")).toHaveCount(0);
  expect(mocks.puts).toHaveLength(1);
});

test("reload reopens the edit sheet from the URL", async ({ page }) => {
  await mockBff(page);
  await page.goto("/coverage");
  await expect(page.getByTestId("channel-edit-sheet")).toHaveCount(0);

  await openSheet(page, "Kas_2_RH");
  await expect(page).toHaveURL(/[?&]edit_channel=Kas_2_RH(&|$)/);

  await page.reload();
  const sheet = page.getByTestId("channel-edit-sheet");
  await expect(sheet).toBeVisible();
  await expect(sheet.getByRole("heading")).toHaveText("Kas 2 RH");
  await expect(page.getByTestId("edit-quantity")).toHaveValue("relative_humidity");

  // Esc closes it and drops the key from the URL.
  await page.keyboard.press("Escape");
  await expect(sheet).toHaveCount(0);
  await expect(page).not.toHaveURL(/edit_channel=/);
});

test("the shared dashboard channel param neither opens the sheet nor carries it away", async ({
  page,
}) => {
  await mockBff(page);
  // An anomaly jump leaves ?channel=… in the URL, and the sidebar carries it here.
  await page.goto("/coverage?channel=co2");
  await expect(page.locator('[data-testid^="channel-row-"]')).toHaveCount(4);
  await expect(page.getByTestId("channel-edit-sheet")).toHaveCount(0);

  // With a sheet open, the nav links carry no edit key to other pages.
  await page.goto("/coverage?edit_channel=Kas_2_RH");
  await expect(page.getByTestId("channel-edit-sheet")).toBeVisible();
  const monitoring = page.getByRole("link", { name: "Monitoring", exact: true });
  await expect(monitoring).toHaveAttribute("href", /^\/monitoring/);
  await expect(monitoring).not.toHaveAttribute("href", /edit_channel|[?&]channel=Kas_2_RH/);
});

test("after reset the form shows the automatic descriptor", async ({ page }) => {
  const automatic = {
    ...CHANNELS[2],
    quantity: "air_temperature",
    unit: "°C",
    declared_by: "adapter",
  };
  await mockBff(page, { put: { status: 200, json: automatic } });
  await page.goto("/coverage");
  await openSheet(page, "Weather_Wind");
  await expect(page.getByTestId("edit-quantity")).toHaveValue("wind_speed");

  await page.getByTestId("action-reset-trigger").click();
  await page.getByTestId("action-reset-confirm").click();

  await expect(page.getByTestId("declaration-saved")).toBeVisible();
  await expect(page.getByTestId("edit-quantity")).toHaveValue("air_temperature");
  await expect(page.getByTestId("edit-unit")).toHaveValue("°C");
});

test("an armed save does not send once the fields became invalid", async ({ page }) => {
  const mocks = await mockBff(page);
  await page.goto("/coverage");
  await openSheet(page, "Kas_1_Temp");
  await page.getByTestId("action-declare-trigger").click();
  await page.getByTestId("edit-location").fill("room 5");
  await page.getByTestId("action-declare-confirm").click();
  await expectNoPutIssued(page, mocks);
});

test("an invalid location shows its rule and blocks saving", async ({ page }) => {
  await mockBff(page);
  await page.goto("/coverage");
  await openSheet(page, "Kas_1_Temp");
  await expect(page.getByTestId("action-declare-trigger")).toBeEnabled();

  await page.getByTestId("edit-location").fill("room 5");
  await expect(page.getByTestId("edit-location-error")).toBeVisible();
  await expect(page.getByTestId("action-declare-trigger")).toBeDisabled();

  await page.getByTestId("edit-location").fill("circuit:A");
  await expect(page.getByTestId("edit-location-error")).toHaveCount(0);
  await expect(page.getByTestId("action-declare-trigger")).toBeEnabled();
});

test("a vocabulary error shows in the sheet instead of the form", async ({ page }) => {
  await mockBff(page, { vocabularyStatus: 500 });
  await page.goto("/coverage?edit_channel=Kas_1_Temp");
  await expect(page.getByTestId("edit-sheet-error")).toContainText("vocabulary down");
  await expect(page.getByTestId("channel-edit-form")).toHaveCount(0);
});

test("the side panel is pinned at full viewport height and stays there after a scroll", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1280, height: 600 });
  await mockBff(page);
  await page.goto("/coverage");
  await openSheet(page, "Kas_1_Temp");

  const sheet = page.getByTestId("channel-edit-sheet");
  const before = await sheet.boundingBox();
  expect(before?.y).toBe(0);
  expect(before?.height).toBe(600);

  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
  expect(await page.evaluate(() => window.scrollY)).toBeGreaterThan(0);
  const after = await sheet.boundingBox();
  expect(after?.y).toBe(0);
  expect(after?.height).toBe(600);
});

const RANGE_ROW = "detector-row-range-Kas_2_RH";
const RANGE_OTHER_ROW = "detector-row-range-Kas_1_Temp";

test("mute alerting needs two clicks, sends the session operator, and covers every binding", async ({
  page,
}) => {
  const mocks = await mockBff(page);
  await page.goto("/coverage");
  const row = page.getByTestId(RANGE_ROW);
  await expect(row.getByTestId("detector-alerting")).toHaveText("Alerting on");
  await expect(page.getByTestId("detector-mute-help")).toContainText(
    "all bindings of this detector",
  );
  // Off in code: no control at all.
  const flatline = page.getByTestId("detector-row-flatline-Kas_1_Temp");
  await expect(flatline.getByTestId("detector-alerting")).toHaveText("Alerting off");
  await expect(flatline.getByRole("button")).toHaveCount(0);

  // First click only arms.
  await row.getByTestId("detector-mute-range-Kas_2_RH-trigger").click();
  await expect(row.getByRole("alertdialog")).toContainText("all bindings of this detector");
  await page.waitForTimeout(300);
  expect(mocks.mutesIssued).toBe(0);

  const getsBefore = mocks.detectorGets;
  await row.getByTestId("detector-mute-range-Kas_2_RH-confirm").click();
  await expect(row.getByTestId("detector-mute-result")).toContainText("Muted.");
  expect(mocks.mutes).toEqual([
    {
      detectorId: "range",
      body: { tenant_id: "tenant_1", muted: true, operator_id: OPERATOR_ID },
    },
  ]);

  // Refetched: both bindings of the kind now show the mute.
  await expect(row.getByTestId("detector-alerting")).toHaveText("Muted by operator");
  await expect(page.getByTestId(RANGE_OTHER_ROW).getByTestId("detector-alerting")).toHaveText(
    "Muted by operator",
  );
  expect(mocks.detectorGets).toBeGreaterThan(getsBefore);
});

test("cancel after arming sends no mute", async ({ page }) => {
  const mocks = await mockBff(page);
  await page.goto("/coverage");
  const row = page.getByTestId(RANGE_ROW);
  await row.getByTestId("detector-mute-range-Kas_2_RH-trigger").click();
  await row.getByTestId("detector-mute-range-Kas_2_RH-cancel").click();
  await page.waitForTimeout(300);
  expect(mocks.mutesIssued).toBe(0);
  await expect(row.getByTestId("detector-alerting")).toHaveText("Alerting on");
});

test("unmute needs two clicks and says alerting can resume from the next run", async ({ page }) => {
  const mocks = await mockBff(page, { rangeMuted: true });
  await page.goto("/coverage");
  const row = page.getByTestId(RANGE_ROW);
  await expect(row.getByTestId("detector-alerting")).toHaveText("Muted by operator");
  await expect(
    row.getByRole("button", { name: "Unmute: detector range, binding Kas_2_RH" }),
  ).toBeVisible();

  // First click only arms.
  await row.getByTestId("detector-mute-range-Kas_2_RH-unmute-trigger").click();
  await expect(row.getByRole("alertdialog")).toContainText("next run");
  await page.waitForTimeout(300);
  expect(mocks.mutesIssued).toBe(0);

  await row.getByTestId("detector-mute-range-Kas_2_RH-unmute-confirm").click();
  await expect(row.getByTestId("detector-mute-result")).toHaveText(
    "Unmuted. Alerting can resume from the next run, and only if the site is within its alert budget.",
  );
  expect(mocks.mutes).toEqual([
    {
      detectorId: "range",
      body: { tenant_id: "tenant_1", muted: false, operator_id: OPERATOR_ID },
    },
  ]);
  await expect(row.getByTestId("detector-alerting")).toHaveText("Alerting on");
});

test("a failed mute shows the API error inline", async ({ page }) => {
  await mockBff(page, { mute: { status: 404, json: { detail: "unknown detector" } } });
  await page.goto("/coverage");
  const row = page.getByTestId(RANGE_ROW);
  await row.getByTestId("detector-mute-range-Kas_2_RH-trigger").click();
  await row.getByTestId("detector-mute-range-Kas_2_RH-confirm").click();
  await expect(row.getByRole("alert")).toHaveText("unknown detector");
  await expect(row.getByTestId("detector-alerting")).toHaveText("Alerting on");
});

test("forced off by the server shows a lock note and no control", async ({ page }) => {
  await mockBff(page, { forcedOff: true });
  await page.goto("/coverage");
  const row = page.getByTestId(RANGE_ROW);
  await expect(row.getByTestId("detector-alerting")).toHaveText("Forced off by server");
  await expect(row.getByTestId("detector-alerting")).toHaveAttribute(
    "title",
    "Alerting is switched off on the server. Only an admin can change this.",
  );
  await expect(row.getByTestId("detector-forced-off-note")).toBeVisible();
  await expect(page.getByTestId("detectors-table").getByRole("button")).toHaveCount(0);
});

test("opening the side panel keeps the table width: the panel overlaps it", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockBff(page);
  await page.goto("/coverage");
  const table = page.getByTestId("channels-table");
  const before = await table.boundingBox();
  await openSheet(page, "Kas_1_Temp");
  await page.evaluate(() => Promise.all(document.getAnimations().map((a) => a.finished)));
  const after = await table.boundingBox();
  const sheet = await page.getByTestId("channel-edit-sheet").boundingBox();
  expect(after?.width).toBe(before?.width);
  expect(sheet?.x ?? 9999).toBeLessThan((after?.x ?? 0) + (after?.width ?? 0));
});

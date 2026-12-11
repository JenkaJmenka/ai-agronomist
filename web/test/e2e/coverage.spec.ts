import { expect, type Page, test } from "@playwright/test";

/** Sensors & coverage page (ADR-041 §3.3): channel list, detectors, edit sheet. BFF mocked. */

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
    updated_at: "2026-12-10T08:00:00Z",
  },
  {
    detector_id: "range",
    binding_key: "Kas_2_RH",
    channels: ["Kas_2_RH"],
    state: "alerting",
    state_reason: null,
    alerting_enabled: true,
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
  /** Bodies of every PUT …/channels/declaration, in order. */
  readonly puts: Record<string, unknown>[];
  /** Number of GET …/channels calls. */
  channelGets: number;
}

async function mockBff(
  page: Page,
  putResponse: { status: number; json: unknown } = { status: 200, json: CHANNELS[0] },
): Promise<Mocks> {
  const mocks: Mocks = { puts: [], channelGets: 0 };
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
  await page.route("**/api/bff/greenhouses/*/detectors?**", (route) =>
    route.fulfill({
      json: { tenant_id: "tenant_1", greenhouse_id: "gh_A", detectors: DETECTORS },
    }),
  );
  await page.route("**/api/bff/greenhouses/*/channels/vocabulary", (route) =>
    route.fulfill({ json: VOCABULARY }),
  );
  await page.route("**/api/bff/greenhouses/*/channels/declaration", (route) => {
    if (route.request().method() !== "PUT") return route.fulfill({ status: 405, json: {} });
    mocks.puts.push(route.request().postDataJSON() as Record<string, unknown>);
    return route.fulfill(putResponse);
  });
  return mocks;
}

async function openSheet(page: Page, key: string) {
  await page.getByTestId(`channel-edit-${key}`).click();
  await expect(page.getByTestId("channel-edit-form")).toBeVisible();
}

test("lists channels with unclassified first and detectors", async ({ page }) => {
  await mockBff(page);
  await page.goto("/coverage");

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
  await page.getByTestId("edit-operator").fill("op-anna");

  const getsBefore = mocks.channelGets;
  await page.getByTestId("action-declare-trigger").click();
  await expect(page.getByTestId("action-declare-confirm")).toBeVisible();
  // Give a wrongly wired first click time to reach the network.
  await page.waitForTimeout(500);
  expect(mocks.puts).toHaveLength(0);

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
      operator_id: "op-anna",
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

  await openSheet(page, "Weather_Wind");
  await expect(page.getByTestId("channel-edit-sheet")).toContainText("Weather Wind");
  await page.getByTestId("edit-operator").fill("op-ben");
  await page.getByTestId("action-reset-trigger").click();
  await page.waitForTimeout(300);
  expect(mocks.puts).toHaveLength(0);
  await page.getByTestId("action-reset-confirm").click();

  await expect(page.getByTestId("declaration-saved")).toBeVisible();
  expect(mocks.puts).toEqual([
    {
      tenant_id: "tenant_1",
      channel_key: "Weather_Wind",
      operator_id: "op-ben",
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
  await page.getByTestId("edit-operator").fill("op-cara");
  await page.getByTestId("action-confirm-absent-trigger").click();
  await page.waitForTimeout(300);
  expect(mocks.puts).toHaveLength(0);
  await page.getByTestId("action-confirm-absent-confirm").click();

  await expect(page.getByTestId("declaration-saved")).toBeVisible();
  expect(mocks.puts).toHaveLength(1);
  expect(mocks.puts[0]).toMatchObject({
    channel_key: "Kas_2_RH",
    operator_id: "op-cara",
    action: "confirm_absent",
    role: null,
  });
});

test("server 422 shows its detail", async ({ page }) => {
  const mocks = await mockBff(page, {
    status: 422,
    json: { detail: "invalid_descriptor:quantity" },
  });
  await page.goto("/coverage");
  await openSheet(page, "Kas_1_Temp");
  await page.getByTestId("edit-operator").fill("op-dan");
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
  await expect(page).toHaveURL(/[?&]channel=Kas_2_RH(&|$)/);

  await page.reload();
  const sheet = page.getByTestId("channel-edit-sheet");
  await expect(sheet).toBeVisible();
  await expect(sheet.getByRole("heading")).toHaveText("Kas 2 RH");
  await expect(page.getByTestId("edit-quantity")).toHaveValue("relative_humidity");

  // Esc closes it and drops the key from the URL.
  await page.keyboard.press("Escape");
  await expect(sheet).toHaveCount(0);
  await expect(page).not.toHaveURL(/channel=/);
});

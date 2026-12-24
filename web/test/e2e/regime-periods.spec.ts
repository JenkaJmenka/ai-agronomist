import { expect, type Page, test } from "@playwright/test";

/** Greenhouse Profile: empty and no-crop periods (ADR-107 D11). Every /api/bff route is mocked. */

interface Period {
  id: string;
  kind: string;
  start_date: string;
  end_date: string | null;
  created_at: string;
  updated_at: string;
}

interface Api {
  rows: Period[];
  readonly writes: { method: string; url: string; body: Record<string, unknown> | null }[];
}

const STAMP = "2026-12-01T00:00:00Z";

async function mockBff(page: Page, initial: Period[]): Promise<Api> {
  const api: Api = { rows: [...initial], writes: [] };
  // Fallback first: Playwright matches the most recently registered route first.
  await page.route("**/api/bff/**", (route) =>
    route.fulfill({ status: 404, json: { message: "not mocked", request_id: "e2e" } }),
  );
  await page.route("**/api/bff/config/**", (route) =>
    route.fulfill({
      json: {
        config: {
          crop: "tomato",
          day_window: { start_hour: 6, end_hour: 18 },
          co2_enrichment: false,
          setpoints: {},
          season_map: {},
        },
        sources: {},
      },
    }),
  );
  await page.route("**/api/bff/greenhouses/*/regime-periods**", async (route) => {
    const request = route.request();
    const method = request.method();
    const url = request.url();
    if (method === "GET") {
      await route.fulfill({
        json: { tenant_id: "tenant_1", greenhouse_id: "gh_A", periods: api.rows },
      });
      return;
    }
    const body = request.postData()
      ? (JSON.parse(request.postData() ?? "{}") as Record<string, unknown>)
      : null;
    api.writes.push({ method, url, body });
    const id = new URL(url).pathname.split("/").pop() ?? "";
    if (method === "POST") {
      const row: Period = {
        id: "p-new",
        kind: String(body?.kind),
        start_date: String(body?.start_date),
        end_date: (body?.end_date as string | null) ?? null,
        created_at: STAMP,
        updated_at: STAMP,
      };
      api.rows = [row, ...api.rows];
      await route.fulfill({ status: 201, json: row });
    } else if (method === "PUT") {
      api.rows = api.rows.map((r) =>
        r.id === id
          ? {
              ...r,
              kind: String(body?.kind),
              start_date: String(body?.start_date),
              end_date: (body?.end_date as string | null) ?? null,
            }
          : r,
      );
      await route.fulfill({ json: api.rows.find((r) => r.id === id) });
    } else {
      api.rows = api.rows.filter((r) => r.id !== id);
      await route.fulfill({ status: 204, body: "" });
    }
  });
  return api;
}

test("a user adds a past period on the Greenhouse Profile page and sees it in the list", async ({
  page,
}) => {
  const api = await mockBff(page, []);
  await page.goto("/greenhouse-profile");
  const section = page.getByTestId("regime-periods");
  await expect(section.getByTestId("regime-periods-empty")).toHaveText(
    "No period is marked for this greenhouse.",
  );

  await section.getByTestId("regime-add").click();
  await expect(page).toHaveURL(/edit_period=new/);
  const panel = page.getByTestId("regime-period-panel");
  await expect(panel.getByRole("heading", { name: "Add period" })).toBeVisible();
  await panel.getByTestId("regime-kind-no_crop").check();
  await panel.getByTestId("regime-start").fill("2024-02-01");
  await panel.getByTestId("regime-end").fill("2024-02-29");
  await panel.getByTestId("regime-save-trigger").click();
  await panel.getByTestId("regime-save-confirm").click();

  await expect(panel).toHaveCount(0);
  await expect(page).not.toHaveURL(/edit_period=/);
  await expect(section.getByRole("status")).toHaveText(
    "Saved. The checks are being re-run in the background. If old alerts for these dates are still shown after a few minutes, open the period and save it again.",
  );
  const row = section.getByTestId("regime-period-p-new");
  await expect(row).toContainText("No crop");
  await expect(row).toContainText("2024-02-01 – 2024-02-29");
  expect(api.writes).toHaveLength(1);
  expect(api.writes[0].method).toBe("POST");
  expect(api.writes[0].body).toMatchObject({
    kind: "no_crop",
    start_date: "2024-02-01",
    end_date: "2024-02-29",
  });
});

test("a user edits and deletes a period", async ({ page }) => {
  const api = await mockBff(page, [
    {
      id: "p-1",
      kind: "empty",
      start_date: "2025-01-05",
      end_date: "2025-01-20",
      created_at: STAMP,
      updated_at: STAMP,
    },
  ]);
  await page.goto("/greenhouse-profile");
  const section = page.getByTestId("regime-periods");
  await section.getByTestId("regime-period-edit-p-1").click();
  await expect(page).toHaveURL(/edit_period=p-1/);
  const panel = page.getByTestId("regime-period-panel");
  await expect(panel.getByRole("heading", { name: "Edit period" })).toBeVisible();
  await expect(panel.getByTestId("regime-start")).toHaveValue("2025-01-05");
  await panel.getByTestId("regime-no-end").check();
  await panel.getByTestId("regime-save-trigger").click();
  await panel.getByTestId("regime-save-confirm").click();

  await expect(panel).toHaveCount(0);
  await expect(section.getByTestId("regime-period-p-1")).toContainText("2025-01-05 – open");
  expect(api.writes[0].method).toBe("PUT");
  expect(new URL(api.writes[0].url).pathname).toMatch(/\/greenhouses\/gh_A\/regime-periods\/p-1$/);
  expect(api.writes[0].body).toMatchObject({ kind: "empty", end_date: null });

  // A reload with the id in the URL reopens the same panel.
  await section.getByTestId("regime-period-edit-p-1").click();
  // Wait until the panel and its id are in the URL before the reload, or the
  // reload can win the race against the client-side URL update.
  await expect(panel.getByRole("heading", { name: "Edit period" })).toBeVisible();
  await expect(page).toHaveURL(/edit_period=p-1/);
  await page.reload();
  await expect(page).toHaveURL(/edit_period=p-1/);
  await expect(panel.getByRole("heading", { name: "Edit period" })).toBeVisible();
  await panel.getByTestId("regime-delete-trigger").click();
  expect(api.writes).toHaveLength(1);
  await panel.getByTestId("regime-delete-confirm").click();

  await expect(panel).toHaveCount(0);
  await expect(section.getByTestId("regime-periods-empty")).toBeVisible();
  expect(api.writes).toHaveLength(2);
  expect(api.writes[1].method).toBe("DELETE");
  expect(new URL(api.writes[1].url).pathname).toMatch(/\/regime-periods\/p-1$/);
});

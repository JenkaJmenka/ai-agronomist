import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { NuqsTestingAdapter } from "nuqs/adapters/testing";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { RegimePeriod } from "@/features/configuration/api/regimePeriods";
import { RegimePeriodsSection } from "@/features/configuration/components/RegimePeriodsSection";

const LIST_URL = "/api/bff/greenhouses/gh_A/regime-periods";
const OVERLAP = "regime_period_overlap: overlaps the empty period from 2025-01-01 to 2025-01-31";
const SAVED_TEXT =
  "Saved. The checks are being re-run in the background. If old alerts for these dates are still shown after a few minutes, open the period and save it again.";
const DELETED_TEXT = "Deleted. The checks are being re-run in the background.";

function period(overrides: Partial<RegimePeriod>): RegimePeriod {
  return {
    id: "p-1",
    kind: "empty",
    start_date: "2025-01-05",
    end_date: "2025-01-20",
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
    ...overrides,
  };
}

interface Call {
  readonly url: string;
  readonly method: string;
  readonly body: Record<string, unknown> | null;
}

/**
 * An in-memory regime-periods API behind a mocked fetch, answering errors in the
 * API's `{ message, request_id }` shape. `failList` makes GET answer 500;
 * `overlapOnCreate` makes POST answer 409 with the overlap text.
 */
function mockApi(
  initial: RegimePeriod[],
  options: { failList?: boolean; overlapOnCreate?: boolean } = {},
) {
  let rows = [...initial];
  const calls: Call[] = [];
  const json = (status: number, body: unknown) =>
    new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : null;
      calls.push({ url, method, body });
      if (method === "GET") {
        if (options.failList)
          return json(500, { message: "database unavailable", request_id: "r-list" });
        return json(200, { tenant_id: "tenant_1", greenhouse_id: "gh_A", periods: rows });
      }
      if (method === "POST") {
        if (options.overlapOnCreate) return json(409, { message: OVERLAP, request_id: "r-409" });
        const row = period({ ...(body as Partial<RegimePeriod>), id: "p-new" });
        rows = [row, ...rows];
        return json(201, row);
      }
      const id = url.split("/").pop()?.split("?")[0] ?? "";
      if (method === "PUT") {
        rows = rows.map((r) => (r.id === id ? { ...r, ...(body as Partial<RegimePeriod>) } : r));
        return json(
          200,
          rows.find((r) => r.id === id),
        );
      }
      rows = rows.filter((r) => r.id !== id);
      return new Response(null, { status: 204 });
    }),
  );
  return calls;
}

function renderSection(search = "?tenant=tenant_1&gh=gh_A") {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <NuqsTestingAdapter searchParams={search}>
      <QueryClientProvider client={client}>
        <RegimePeriodsSection />
      </QueryClientProvider>
    </NuqsTestingAdapter>,
  );
}

function confirm(prefix: string) {
  fireEvent.click(screen.getByTestId(`${prefix}-trigger`));
  fireEvent.click(screen.getByTestId(`${prefix}-confirm`));
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("RegimePeriodsSection", () => {
  it("lists the periods with kind and dates", async () => {
    mockApi([
      period({ id: "p-1", kind: "empty", start_date: "2025-01-05", end_date: "2025-01-20" }),
      period({ id: "p-2", kind: "no_crop", start_date: "2024-06-01", end_date: null }),
    ]);
    renderSection();
    const first = await screen.findByTestId("regime-period-p-1");
    expect(first).toHaveTextContent("Empty greenhouse");
    expect(first).toHaveTextContent("2025-01-05 – 2025-01-20");
    const second = screen.getByTestId("regime-period-p-2");
    expect(second).toHaveTextContent("No crop");
    expect(second).toHaveTextContent("2024-06-01 – open");
    expect(within(second).getByRole("button", { name: /Edit/ })).toBeTruthy();
  });

  it("shows the empty text", async () => {
    mockApi([]);
    renderSection();
    expect(await screen.findByTestId("regime-periods-empty")).toHaveTextContent(
      "No period is marked for this greenhouse.",
    );
  });

  it("shows an inline error when the list fails", async () => {
    mockApi([], { failList: true });
    renderSection();
    const alert = await screen.findByTestId("regime-periods-error");
    expect(alert.getAttribute("role")).toBe("alert");
    expect(alert).toHaveTextContent("database unavailable");
    // The section itself stays rendered: the error did not go to an error boundary.
    expect(screen.getByTestId("regime-add")).toBeTruthy();
  });

  it("opens the shared side panel to add and closes it after a save", async () => {
    const calls = mockApi([]);
    renderSection();
    await screen.findByTestId("regime-periods-empty");
    fireEvent.click(screen.getByTestId("regime-add"));
    const panel = screen.getByTestId("regime-period-panel");
    expect(panel.getAttribute("role")).toBe("dialog");
    expect(within(panel).getByRole("heading", { name: "Add period" })).toBeTruthy();
    fireEvent.change(screen.getByTestId("regime-start"), { target: { value: "2024-11-01" } });
    fireEvent.click(screen.getByTestId("regime-no-end"));
    confirm("regime-save");
    await waitFor(() => expect(screen.queryByTestId("regime-period-panel")).toBeNull());
    expect(screen.getByRole("status")).toHaveTextContent(SAVED_TEXT);
    expect(await screen.findByTestId("regime-period-p-new")).toHaveTextContent("2024-11-01 – open");
    const post = calls.find((c) => c.method === "POST");
    expect(post?.url).toBe(LIST_URL);
    expect(post?.body).toMatchObject({ kind: "empty", start_date: "2024-11-01", end_date: null });
  });

  it("opens the panel with the values of the edited period", async () => {
    mockApi([
      period({ id: "p-7", kind: "no_crop", start_date: "2025-03-02", end_date: "2025-03-09" }),
    ]);
    renderSection();
    fireEvent.click(await screen.findByTestId("regime-period-edit-p-7"));
    const panel = screen.getByTestId("regime-period-panel");
    expect(within(panel).getByRole("heading", { name: "Edit period" })).toBeTruthy();
    expect((screen.getByTestId("regime-kind-no_crop") as HTMLInputElement).checked).toBe(true);
    expect((screen.getByTestId("regime-start") as HTMLInputElement).value).toBe("2025-03-02");
    expect((screen.getByTestId("regime-end") as HTMLInputElement).value).toBe("2025-03-09");
    expect((screen.getByTestId("regime-no-end") as HTMLInputElement).checked).toBe(false);
  });

  it("removes a period after the two-step delete", async () => {
    const calls = mockApi([period({ id: "p-3" })]);
    renderSection();
    fireEvent.click(await screen.findByTestId("regime-period-edit-p-3"));
    fireEvent.click(screen.getByTestId("regime-delete-trigger"));
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    fireEvent.click(screen.getByTestId("regime-delete-confirm"));
    await waitFor(() => expect(screen.queryByTestId("regime-period-panel")).toBeNull());
    expect(await screen.findByTestId("regime-periods-empty")).toBeTruthy();
    expect(screen.queryByTestId("regime-period-p-3")).toBeNull();
    const del = calls.find((c) => c.method === "DELETE");
    expect(del?.url).toBe(`${LIST_URL}/p-3?tenant_id=tenant_1`);
    const status = screen.getByTestId("regime-periods-saved");
    expect(status.getAttribute("role")).toBe("status");
    expect(status.textContent).toBe(DELETED_TEXT);
    expect(status.textContent).not.toMatch(/Saved/);
  });

  it("shows the overlap text of a 409 in the form and keeps the panel open", async () => {
    const calls = mockApi([period({ id: "p-1" })], { overlapOnCreate: true });
    renderSection();
    await screen.findByTestId("regime-period-p-1");
    fireEvent.click(screen.getByTestId("regime-add"));
    fireEvent.change(screen.getByTestId("regime-start"), { target: { value: "2025-01-10" } });
    fireEvent.click(screen.getByTestId("regime-no-end"));
    confirm("regime-save");
    const panel = screen.getByTestId("regime-period-panel");
    await waitFor(() =>
      expect(
        within(panel)
          .getAllByRole("alert")
          .map((a) => a.textContent),
      ).toContain(OVERLAP),
    );
    expect(calls.some((c) => c.method === "POST")).toBe(true);
    expect(screen.getByTestId("regime-period-panel")).toBeTruthy();
    expect(screen.queryByRole("status")).toBeNull();
    expect(screen.queryByTestId("regime-periods-saved")).toBeNull();
    const items = within(screen.getByTestId("regime-periods-list")).getAllByRole("listitem");
    expect(items).toHaveLength(1);
    expect(screen.getByTestId("regime-period-p-1")).toBeTruthy();
    expect(screen.queryByTestId("regime-period-p-new")).toBeNull();
  });
});

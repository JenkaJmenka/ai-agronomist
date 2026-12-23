import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ModelRegistryPanel } from "@/features/operations/components/ModelRegistryPanel";

// fetch is mocked: no test reaches the BFF, and no real model is deleted.
const fetchMock = vi.fn<typeof fetch>();

const TENANT = "tenant_test";
const VERSIONS_URL = `/api/bff/models/${TENANT}/versions`;
let storedVersions: { model_id: string; is_active: boolean; model_type: string }[] = [];

function json(body: unknown): Response {
  return new Response(JSON.stringify(body), { status: 200 });
}

beforeEach(() => {
  storedVersions = [
    { model_id: "m-1", is_active: true, model_type: "lstm_vae" },
    { model_id: "m-2", is_active: false, model_type: "lstm_vae" },
  ];
  fetchMock.mockImplementation(async (input, init) => {
    if (String(input) === VERSIONS_URL && init?.method === "DELETE") {
      const deleted = storedVersions.length;
      storedVersions = [];
      return json({ status: "success", deleted_versions: deleted, message: "ok" });
    }
    if (String(input) === VERSIONS_URL) return json(storedVersions);
    return new Response("{}", { status: 404 });
  });
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  fetchMock.mockReset();
});

function renderPanel() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <ModelRegistryPanel tenant={TENANT} />
    </QueryClientProvider>,
  );
}

const deleteCalls = () =>
  fetchMock.mock.calls.filter(([, init]) => init?.method === "DELETE").map(([url]) => String(url));

describe("ModelRegistryPanel — delete all models", () => {
  it("arming the bulk delete sends nothing and names the tenant and the version count", async () => {
    renderPanel();

    fireEvent.click(await screen.findByTestId("clear-models-trigger"));

    const dialog = screen.getByRole("alertdialog", { name: "Yes, delete all models" });
    expect(dialog).toHaveTextContent(`all 2 model versions for tenant ${TENANT}`);
    expect(dialog).toHaveTextContent("cannot be undone");
    expect(deleteCalls()).toEqual([]);
  });

  it("cancel disarms without any DELETE", async () => {
    renderPanel();

    fireEvent.click(await screen.findByTestId("clear-models-trigger"));
    fireEvent.click(screen.getByTestId("clear-models-cancel"));

    expect(screen.getByTestId("clear-models-trigger")).toBeInTheDocument();
    expect(deleteCalls()).toEqual([]);
  });

  it("the confirm click calls DELETE on the tenant's versions route and reports the count", async () => {
    renderPanel();

    fireEvent.click(await screen.findByTestId("clear-models-trigger"));
    fireEvent.click(screen.getByTestId("clear-models-confirm"));

    await waitFor(() => expect(deleteCalls()).toEqual([VERSIONS_URL]));
    expect(await screen.findByTestId("clear-models-result")).toHaveTextContent(
      `Deleted 2 model versions for ${TENANT}.`,
    );
    // The list refetches after the delete and shows the empty state.
    expect(await screen.findByText(/No trained models for this tenant/)).toBeInTheDocument();
  });

  it("shows no bulk delete when the tenant has no models", async () => {
    storedVersions = [];
    renderPanel();

    expect(await screen.findByText(/No trained models for this tenant/)).toBeInTheDocument();
    expect(screen.queryByTestId("clear-models-trigger")).not.toBeInTheDocument();
  });
});

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { type UploadMode, useCsvUpload } from "@/features/operations/hooks/useCsvUpload";

// fetch is mocked: no test reaches the BFF or a real tenant.
const fetchMock = vi.fn<typeof fetch>();

const SYNC_BODY = { sequences_processed: 1, anomalies_detected: 0 };
const ASYNC_BODY = { job_id: "job-1", portion_count: 1, poll_url: "/api/jobs/job-1" };

beforeEach(() => {
  fetchMock.mockImplementation(async (input) => {
    const body = String(input).endsWith("/upload-async") ? ASYNC_BODY : SYNC_BODY;
    return new Response(JSON.stringify(body), { status: 200 });
  });
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  fetchMock.mockReset();
});

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

async function runUpload(mode: UploadMode, retrain: boolean) {
  const { result } = renderHook(() => useCsvUpload(), { wrapper });
  const file = new File(["timestamp,temp\n"], "readings.csv", { type: "text/csv" });
  act(() => result.current.upload({ tenant: "tenant_t", gh: "gh_t", file, mode, retrain }));
  await waitFor(() => expect(result.current.outcome).not.toBeNull());
  expect(fetchMock).toHaveBeenCalledTimes(1);
  const [url, init] = fetchMock.mock.calls[0] ?? [];
  const form = init?.body;
  if (!(form instanceof FormData)) throw new Error("upload body is not FormData");
  return { url: String(url), form, outcome: result.current.outcome };
}

describe("useCsvUpload — train_model flag", () => {
  it("analyze without retrain runs the sync route with train_model=false", async () => {
    const { url, form, outcome } = await runUpload("analyze", false);

    expect(url).toBe("/api/bff/inference/upload");
    expect(form.get("train_model")).toBe("false");
    expect(form.get("persist_data")).toBe("false");
    expect(outcome?.kind).toBe("sync");
  });

  it("analyze with retrain queues a worker job with train_model=true and no persistence", async () => {
    const { url, form, outcome } = await runUpload("analyze", true);

    expect(url).toBe("/api/bff/inference/upload-async");
    expect(form.get("train_model")).toBe("true");
    expect(form.get("persist_data")).toBe("false");
    expect(outcome?.kind).toBe("job");
  });

  it("ingest with retrain sends train_model=true and persist_data=true", async () => {
    const { url, form } = await runUpload("persist", true);

    expect(url).toBe("/api/bff/inference/upload-async");
    expect(form.get("train_model")).toBe("true");
    expect(form.get("persist_data")).toBe("true");
    expect(form.get("tenant_id")).toBe("tenant_t");
  });

  it("ingest without retrain sends train_model=false", async () => {
    const { url, form } = await runUpload("persist", false);

    expect(url).toBe("/api/bff/inference/upload-async");
    expect(form.get("train_model")).toBe("false");
    expect(form.get("persist_data")).toBe("true");
  });
});

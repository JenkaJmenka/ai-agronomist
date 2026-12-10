import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { UploadPanel } from "@/features/operations/components/UploadPanel";
import type { CsvUploadState, UploadOutcome } from "@/features/operations/hooks/useCsvUpload";

// ---------------------------------------------------------------------------
// Mocks
//
// useCsvUpload owns the react-query mutation; stubbing it lets each test set
// the outcome it needs without a QueryClientProvider or a network call.
// ---------------------------------------------------------------------------

function uploadState(outcome: UploadOutcome | null): CsvUploadState {
  return {
    validation: null,
    isValidating: false,
    validateFile: vi.fn(),
    resetValidation: vi.fn(),
    upload: vi.fn(),
    isUploading: false,
    outcome,
    uploadError: null,
    resetUpload: vi.fn(),
  };
}

const useCsvUploadMock = vi.fn<() => CsvUploadState>();
vi.mock("@/features/operations/hooks/useCsvUpload", () => ({
  useCsvUpload: () => useCsvUploadMock(),
}));

beforeEach(() => {
  useCsvUploadMock.mockReturnValue(uploadState(null));
});

afterEach(cleanup);

const renderPanel = () => render(<UploadPanel tenant="tenant_1" gh="gh_A" />);

describe("UploadPanel — preview note", () => {
  it("shows the preview note while the analyze mode is selected (the default mode)", () => {
    renderPanel();

    const note = screen.getByTestId("upload-preview-note");
    expect(note).toHaveTextContent("quick checks only");
    expect(note).toHaveTextContent("per-site checks run after the data is ingested");
  });

  it("hides the preview note when 'Ingest data' is selected", () => {
    renderPanel();

    fireEvent.click(screen.getByRole("radio", { name: "Ingest data" }));

    expect(screen.getByRole("radio", { name: "Ingest data" })).toBeChecked();
    expect(screen.queryByTestId("upload-preview-note")).not.toBeInTheDocument();
  });
});

describe("UploadPanel — deep-checks note on the result", () => {
  it("shows the deep-checks note after a sync outcome with data_persisted false", () => {
    useCsvUploadMock.mockReturnValue(
      uploadState({
        kind: "sync",
        result: { sequences_processed: 3, anomalies_detected: 0, data_persisted: false },
      }),
    );
    renderPanel();

    const note = screen.getByTestId("upload-deep-checks-note");
    expect(note).toHaveTextContent("per-site checks did not run on this preview");
    expect(note).toHaveTextContent('"Ingest data"');
  });

  it("shows the deep-checks note after a sync outcome without a data_persisted key", () => {
    useCsvUploadMock.mockReturnValue(
      uploadState({ kind: "sync", result: { sequences_processed: 3, anomalies_detected: 0 } }),
    );
    renderPanel();

    expect(screen.getByTestId("upload-deep-checks-note")).toBeInTheDocument();
  });

  it("hides the deep-checks note after a sync outcome with data_persisted true", () => {
    useCsvUploadMock.mockReturnValue(
      uploadState({
        kind: "sync",
        result: { sequences_processed: 3, anomalies_detected: 0, data_persisted: true },
      }),
    );
    renderPanel();

    expect(screen.getByText("Analysis complete.")).toBeInTheDocument();
    expect(screen.queryByTestId("upload-deep-checks-note")).not.toBeInTheDocument();
  });

  it("shows no deep-checks note after a job outcome", () => {
    useCsvUploadMock.mockReturnValue(
      uploadState({
        kind: "job",
        accepted: { job_id: "job-1", portion_count: 1, poll_url: "/jobs/job-1" },
      }),
    );
    renderPanel();

    expect(screen.getByText("job-1")).toBeInTheDocument();
    expect(screen.queryByTestId("upload-deep-checks-note")).not.toBeInTheDocument();
  });
});

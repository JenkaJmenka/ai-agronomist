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

describe("UploadPanel — retrain toggle", () => {
  function readyState(): CsvUploadState {
    return {
      ...uploadState(null),
      validation: { isValid: true, errors: [], warnings: [] },
    };
  }

  function pickFile() {
    const file = new File(["timestamp,temp\n"], "readings.csv", { type: "text/csv" });
    fireEvent.change(screen.getByTestId("upload-file-input"), { target: { files: [file] } });
    return file;
  }

  it("is off by default and the upload carries retrain=false", () => {
    const state = readyState();
    useCsvUploadMock.mockReturnValue(state);
    renderPanel();
    const file = pickFile();

    expect(screen.getByTestId("upload-retrain-toggle")).not.toBeChecked();
    fireEvent.click(screen.getByTestId("upload-submit"));
    expect(state.upload).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId("upload-confirm"));

    expect(state.upload).toHaveBeenCalledWith({
      tenant: "tenant_1",
      gh: "gh_A",
      file,
      mode: "analyze",
      retrain: false,
    });
  });

  it("checked, the confirm step says so and the upload carries retrain=true", () => {
    const state = readyState();
    useCsvUploadMock.mockReturnValue(state);
    renderPanel();
    const file = pickFile();

    fireEvent.click(screen.getByRole("radio", { name: "Ingest data" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Retrain model from this upload" }));
    fireEvent.click(screen.getByTestId("upload-submit"));

    expect(screen.getByRole("alertdialog", { name: "Confirm upload" })).toHaveTextContent(
      "Ingest data + retrain the model?",
    );
    fireEvent.click(screen.getByTestId("upload-confirm"));

    expect(state.upload).toHaveBeenCalledWith({
      tenant: "tenant_1",
      gh: "gh_A",
      file,
      mode: "persist",
      retrain: true,
    });
  });
});

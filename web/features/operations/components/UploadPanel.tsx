"use client";

import Link from "next/link";
import { type ChangeEvent, useState } from "react";

import { Button } from "@/components/ui/Button";
import { type UploadMode, useCsvUpload } from "@/features/operations/hooks/useCsvUpload";

const MODE_LABELS: Readonly<Record<UploadMode, string>> = {
  analyze: "Find anomalies (no persistence)",
  persist: "Ingest data",
};

/** Same wording as the Streamlit "Retrain model from this upload" checkbox. */
const RETRAIN_HELP =
  "Trains a new model from this CSV even if the tenant already has one. When unchecked, a model is trained only when none exists yet.";

/** Shown while the preview mode is selected (ADR-030 §3.3, §13 decision 1). */
const PREVIEW_NOTE =
  "A preview runs the quick checks only. The per-site checks run after the data is ingested.";

/** Shown under a sync result whose data was not persisted. */
const DEEP_CHECKS_NOTE = `The per-site checks did not run on this preview. Choose "${MODE_LABELS.persist}" to run them on the ingested data.`;

interface UploadPanelProps {
  readonly tenant: string;
  readonly gh: string;
}

/**
 * CSV upload with client-side pre-validation and a two-step confirm: the
 * first click validates and shows a summary; only the explicit confirm
 * click POSTs (plan §8 P4 gate). Analyze-only runs sync inference; an
 * ingest or a retrain queues a worker job surfaced on /jobs.
 */
export function UploadPanel({ tenant, gh }: UploadPanelProps) {
  const [file, setFile] = useState<File | null>(null);
  const [mode, setMode] = useState<UploadMode>("analyze");
  const [retrain, setRetrain] = useState(false);
  const [isConfirming, setIsConfirming] = useState(false);
  const {
    validation,
    isValidating,
    validateFile,
    resetValidation,
    upload,
    isUploading,
    outcome,
    uploadError,
    resetUpload,
  } = useCsvUpload();

  const handleFileChange = (event: ChangeEvent<HTMLInputElement>) => {
    const selected = event.target.files?.[0] ?? null;
    setFile(selected);
    setIsConfirming(false);
    resetValidation();
    resetUpload();
    if (selected) void validateFile(selected);
  };

  const handleUploadClick = () => setIsConfirming(true);

  const handleConfirm = () => {
    if (!file) return;
    setIsConfirming(false);
    upload({ tenant, gh, file, mode, retrain });
  };

  const canUpload = Boolean(file) && validation?.isValid === true && !isUploading;

  return (
    <div className="space-y-4">
      <label className="block text-sm">
        <span className="font-medium">CSV file</span>
        <input
          type="file"
          accept=".csv,text/csv"
          data-testid="upload-file-input"
          onChange={handleFileChange}
          className="mt-1 block w-full text-sm text-text-muted file:mr-3 file:rounded-[var(--radius-control)] file:border file:border-border file:bg-bg-elevated file:px-3 file:py-1.5 file:text-sm file:text-text"
        />
      </label>

      <fieldset className="space-y-1">
        <legend className="text-sm font-medium">After upload</legend>
        {(Object.keys(MODE_LABELS) as UploadMode[]).map((value) => (
          <label key={value} className="flex items-center gap-2 text-sm">
            <input
              type="radio"
              name="upload-mode"
              value={value}
              checked={mode === value}
              onChange={() => setMode(value)}
              className="accent-accent"
            />
            {MODE_LABELS[value]}
          </label>
        ))}
      </fieldset>
      <div className="space-y-1">
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={retrain}
            onChange={(event) => setRetrain(event.target.checked)}
            data-testid="upload-retrain-toggle"
            className="accent-accent"
          />
          Retrain model from this upload
        </label>
        <p className="text-xs text-text-muted">{RETRAIN_HELP}</p>
      </div>
      {mode === "analyze" ? (
        <p data-testid="upload-preview-note" className="text-sm text-text-muted">
          {PREVIEW_NOTE}
        </p>
      ) : null}

      {isValidating ? <p className="text-sm text-text-muted">Validating…</p> : null}
      {validation?.errors.map((message) => (
        <p key={message} role="alert" className="text-sm text-sev-critical">
          {message}
        </p>
      ))}
      {validation?.warnings.map((message) => (
        <p key={message} role="status" className="text-sm text-sev-warning">
          {message}
        </p>
      ))}

      {isConfirming && file ? (
        <div
          role="alertdialog"
          aria-label="Confirm upload"
          className="space-y-3 rounded-[var(--radius-control)] border border-accent/40 bg-accent/5 p-3"
        >
          <p className="text-sm">
            Upload <span className="font-semibold">{file.name}</span> (
            {(file.size / 1024).toFixed(1)} kB) for{" "}
            <span className="font-semibold tabular-nums">
              {tenant} / {gh}
            </span>{" "}
            — {MODE_LABELS[mode]}
            {retrain ? " + retrain the model" : ""}?
          </p>
          <div className="flex gap-2">
            <Button onClick={handleConfirm} data-testid="upload-confirm">
              Confirm upload
            </Button>
            <Button
              variant="secondary"
              onClick={() => setIsConfirming(false)}
              data-testid="upload-cancel"
            >
              Cancel
            </Button>
          </div>
        </div>
      ) : (
        <Button onClick={handleUploadClick} disabled={!canUpload} data-testid="upload-submit">
          {isUploading ? "Uploading…" : "Upload"}
        </Button>
      )}

      {uploadError ? (
        <p role="alert" className="text-sm text-sev-critical">
          Upload failed: {uploadError.message}
        </p>
      ) : null}

      {outcome?.kind === "sync" ? (
        <div role="status" className="space-y-1 text-sm">
          <p className="font-medium text-sev-normal">Analysis complete.</p>
          <p className="tabular-nums text-text-muted">
            {outcome.result.sequences_processed ?? 0} sequences processed ·{" "}
            {outcome.result.anomalies_detected ?? 0} anomalies detected
          </p>
          {outcome.result.data_persisted !== true ? (
            <p data-testid="upload-deep-checks-note" className="text-sm text-text-muted">
              {DEEP_CHECKS_NOTE}
            </p>
          ) : null}
          <Link href="/anomalies" className="text-accent underline">
            Review on the Anomaly Detection page →
          </Link>
        </div>
      ) : null}
      {outcome?.kind === "job" ? (
        <div role="status" className="space-y-1 text-sm">
          <p className="font-medium text-sev-normal">
            Upload job accepted: <span className="font-mono">{outcome.accepted.job_id}</span>
          </p>
          <Link href="/jobs" className="text-accent underline">
            Follow live progress on Job Monitoring →
          </Link>
        </div>
      ) : null}
    </div>
  );
}

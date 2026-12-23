"use client";

import type { ReactNode } from "react";

import { Skeleton } from "@/components/ui/Skeleton";
import type {
  DetectorEvidence as Evidence,
  FactValue,
  PairEvidence,
} from "@/features/anomalies/api/detectorEvidence";
import { useDetectorEvidence } from "@/features/anomalies/hooks/useDetectorEvidence";
import {
  alertLimits,
  factLabel,
  formatNumber,
  formatShare,
} from "@/features/anomalies/lib/formatEvidence";

interface Row {
  readonly label: string;
  readonly value: string;
  readonly testId?: string;
}

function factText(value: FactValue): string {
  if (typeof value === "number") return formatNumber(value);
  if (typeof value === "boolean") return value ? "yes" : "no";
  return value ?? "—";
}

function pairRows(evidence: Evidence, pair: PairEvidence): Row[] {
  const rows: Row[] = [];
  if (evidence.residual_description) {
    rows.push({ label: "Difference", value: evidence.residual_description });
  }
  rows.push({
    label: "Mean difference in the episode",
    value: formatNumber(pair.residual_mean),
    testId: "evidence-residual-mean",
  });
  rows.push({
    label: "Clean band",
    value: `${formatNumber(pair.clean_band_median)} ± ${formatNumber(pair.clean_band_scale)}`,
    testId: "evidence-clean-band",
  });
  const limits = alertLimits(pair.clean_band_median, pair.clean_band_scale, pair.k);
  if (limits) {
    rows.push({
      label: "Alert limits",
      value: `${formatNumber(limits.lower)} to ${formatNumber(limits.upper)} (k = ${formatNumber(pair.k)})`,
      testId: "evidence-alert-limits",
    });
  }
  rows.push({
    label: "Share beyond the limits",
    value: formatShare(pair.share_beyond_k),
    testId: "evidence-share-beyond-k",
  });
  rows.push({
    label: "Window",
    value: `${formatNumber(pair.window_minutes)} min`,
    testId: "evidence-window",
  });
  if (pair.regime) rows.push({ label: "Regime", value: pair.regime });
  if (pair.season) rows.push({ label: "Season", value: pair.season });
  if (pair.calibration) rows.push({ label: "Calibration", value: pair.calibration });
  return rows;
}

function factRows(evidence: Evidence): Row[] {
  const rows: Row[] = Object.keys(evidence.facts)
    .sort()
    .map((key) => ({ label: factLabel(key), value: factText(evidence.facts[key] ?? null) }));
  if (evidence.sample_count !== null) {
    rows.push({ label: "Samples", value: formatNumber(evidence.sample_count) });
  }
  if (evidence.duration_hours !== null) {
    rows.push({ label: "Duration", value: `${formatNumber(evidence.duration_hours)} h` });
  }
  return rows;
}

function RowList({ rows, testId }: { readonly rows: readonly Row[]; readonly testId: string }) {
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-sm" data-testid={testId}>
      {rows.map((row) => (
        <div key={row.label} className="contents">
          <dt className="text-text-muted">{row.label}</dt>
          <dd className="tabular-nums text-text" data-testid={row.testId}>
            {row.value}
          </dd>
        </div>
      ))}
    </dl>
  );
}

/**
 * The numbers a site detector stored for one episode (ADR-099 D6). One component on every page;
 * it branches only on `available`, the pair block and the presence of values, never on a
 * detector id, a channel name or a unit.
 */
export function DetectorEvidence({ recordId }: { readonly recordId: string }) {
  const query = useDetectorEvidence(recordId);

  let body: ReactNode;
  if (query.isLoading) {
    body = (
      <div data-testid="detector-evidence-loading">
        <Skeleton className="h-12 w-full" />
      </div>
    );
  } else if (query.isError) {
    body = (
      <p role="alert" data-testid="detector-evidence-error" className="text-sm text-sev-critical">
        Could not load the detector evidence.
      </p>
    );
  } else if (!query.data?.available) {
    body = (
      <p data-testid="detector-evidence-empty" className="text-sm text-text-muted">
        No detector evidence is stored for this episode.
      </p>
    );
  } else {
    const evidence = query.data;
    const facts = factRows(evidence);
    body = (
      <div className="space-y-2">
        {evidence.pair ? (
          <div data-testid="detector-evidence-pair">
            <RowList
              rows={pairRows(evidence, evidence.pair)}
              testId="detector-evidence-pair-list"
            />
          </div>
        ) : null}
        {facts.length > 0 ? <RowList rows={facts} testId="detector-evidence-facts" /> : null}
      </div>
    );
  }

  return (
    <section data-testid="detector-evidence" className="space-y-1.5">
      <h3 className="text-sm font-semibold">Detector evidence</h3>
      {body}
    </section>
  );
}

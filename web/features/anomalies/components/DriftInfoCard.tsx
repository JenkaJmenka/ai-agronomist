import Link from "next/link";

import type { DriftInfoItem } from "@/features/anomalies/api/episodes";
import { channelUnit } from "@/features/anomalies/lib/formatEpisode";
import { directionWord } from "@/features/drift-watch/lib/driftSeries";

/** Label text shown when an input has been reviewed and labelled. */
const LABEL_TEXT: Readonly<Record<NonNullable<DriftInfoItem["label"]>, string>> = {
  confirmed_drift: "Confirmed drift",
  false_alarm: "False alarm",
};

/**
 * Reason line for why no alert fired. The server always sends a reason
 * (stored, or derived from the ADR-013 gate); the fallbacks only cover an
 * older API response without one.
 */
function alertStateReason(item: DriftInfoItem): string {
  if (item.alert_state_reason) return `Alerts off — ${item.alert_state_reason}`;
  if (item.input_status === "shadow") return "Alerts off — test mode (shadow)";
  if (item.alert_state === "suspended") return "Alerts suspended";
  return "Alerts off";
}

/** Signed offset text e.g. "+0.8 °C"; omitted when offset_robust is null. */
function formatOffset(item: DriftInfoItem): string | null {
  if (item.offset_robust === null) return null;
  const unit = channelUnit(item.target_channel);
  const sign = item.direction === "+" ? "+" : "−";
  return `${sign}${Math.abs(item.offset_robust).toFixed(1)}${unit}`;
}

/**
 * Information card for a drift episode whose alert gate is off (ADR-013 §6).
 *
 * These are explicitly NOT alerts. The card uses neutral/muted styling to
 * distinguish it visually from DriftAlertCard (which uses a warning chip).
 * The "Info · not an alert" badge reinforces this in text. Alert counters,
 * filter counts and badges must never count these items.
 *
 * Section placement: a separate collapsible section below the alert episodes
 * in EpisodeTable. That keeps the alert feed uncluttered — operators scanning
 * for alerts can collapse or ignore the section — while still surfacing the
 * information for operators who want it.
 */
export function DriftInfoCard({ item }: { readonly item: DriftInfoItem }) {
  const offset = formatOffset(item);
  const firstSeen = item.first_detected_ts.replace("T", " ").slice(0, 16);
  const status = item.ongoing ? "ongoing" : "ended";
  const dWord = directionWord(item.direction);

  return (
    <div
      className="rounded-[var(--radius-card)] border border-border bg-bg px-4 py-3 text-sm"
      data-testid="drift-info-card"
    >
      {/* Header row: name + "Info · not an alert" badge */}
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium" data-testid="drift-info-name">
          {item.input_name}
        </span>
        <span
          className="inline-flex items-center rounded px-1.5 py-0.5 text-xs font-medium bg-bg-sidebar text-text-muted"
          data-testid="drift-info-badge"
        >
          Info · not an alert
        </span>
      </div>

      {/* Main text */}
      <p className="mt-1 text-text" data-testid="drift-info-summary">
        Possible slow drift ({dWord}
        {offset !== null ? (
          <>
            {", "}
            <span className="tabular-nums">{offset}</span>
          </>
        ) : null}
        ), first seen {firstSeen}, {status}.
      </p>

      {/* Muted reason line */}
      <p className="mt-0.5 text-xs text-text-muted" data-testid="drift-info-reason">
        {alertStateReason(item)}
      </p>

      {/* Optional label */}
      {item.label !== null ? (
        <p className="mt-0.5 text-xs text-text-muted" data-testid="drift-info-label">
          Marked: {LABEL_TEXT[item.label]}
        </p>
      ) : null}

      {/* Drift Watch link */}
      <p className="mt-1 text-xs">
        <Link
          href={item.drift_watch_link}
          className="font-medium text-accent hover:underline"
          data-testid="drift-info-link"
        >
          Open in Drift Watch
        </Link>
      </p>
    </div>
  );
}

"use client";

import Link from "next/link";
import type { CSSProperties } from "react";

import type { EpisodeRibbon } from "@/features/drift-watch/lib/driftChartData";
import { directionWord } from "@/features/drift-watch/lib/driftSeries";

/** The uPlot plot area in CSS pixels, relative to the chart's container. */
export interface PlotRect {
  readonly left: number;
  readonly top: number;
  readonly width: number;
  readonly height: number;
}

/** Ribbon height in CSS pixels (ADR-117 D7). */
export const RIBBON_HEIGHT_PX = 6;

/** The tokens of `BAND_CLASSES` (lib/driftSeries.ts), one per label. */
const LABEL_TOKEN: Record<EpisodeRibbon["label"], string> = {
  unlabelled: "var(--sev-warning)",
  confirmed_drift: "var(--sev-ok)",
  false_alarm: "var(--text-muted)",
};

const LABEL_TEXT: Record<EpisodeRibbon["label"], string> = {
  unlabelled: "not labelled",
  confirmed_drift: "confirmed drift",
  false_alarm: "false alarm",
};

interface DriftEpisodeRibbonProps {
  readonly ribbons: readonly EpisodeRibbon[];
  /** Null until the chart has drawn once: the overlay then spans the container's top. */
  readonly rect: PlotRect | null;
  /** Whether the page's episode is still open; picks the highlighted ribbon's text. */
  readonly ongoing: boolean;
  /** When the page's episode ended (ISO); shown when it is not ongoing. */
  readonly endedText: string | null;
  /** The chart URL of another episode; without it, the other ribbons are not links. */
  readonly ribbonHref?: (ribbon: EpisodeRibbon) => string | undefined;
}

function barStyle(ribbon: EpisodeRibbon): CSSProperties {
  const token = LABEL_TOKEN[ribbon.label];
  return {
    left: `${ribbon.left * 100}%`,
    width: `${ribbon.width * 100}%`,
    color: token,
    backgroundColor: ribbon.suppressed ? `color-mix(in srgb, ${token} 24%, transparent)` : token,
    ...(ribbon.suppressed ? { outline: `1px dashed ${token}`, outlineOffset: -1 } : {}),
  };
}

/**
 * Stored episodes as 6 px bars along the top of the main chart's plot area (ADR-117 D7),
 * coloured by label, dashed when suppressed. The page's episode carries its text; every other
 * bar links to that episode's chart when `ribbonHref` gives a URL.
 */
export function DriftEpisodeRibbon({
  ribbons,
  rect,
  ongoing,
  endedText,
  ribbonHref,
}: DriftEpisodeRibbonProps) {
  const frame: CSSProperties = rect
    ? { left: rect.left, top: rect.top, width: rect.width, height: RIBBON_HEIGHT_PX }
    : { left: 0, right: 0, top: 0, height: RIBBON_HEIGHT_PX };
  const highlightText = ongoing ? "Episode · ongoing" : `Episode · ended ${endedText ?? ""}`.trim();

  return (
    <div className="pointer-events-none absolute" style={frame} data-testid="episode-ribbons">
      {ribbons.map((ribbon) => {
        const common = {
          "data-testid": "episode-ribbon",
          "data-label": ribbon.label,
          "data-suppressed": String(ribbon.suppressed),
          "data-highlighted": String(ribbon.highlighted),
          className: "absolute inset-y-0 rounded-sm",
          style: barStyle(ribbon),
        };
        const name = `${directionWord(ribbon.direction)} episode, ${LABEL_TEXT[ribbon.label]}${
          ribbon.suppressed ? ", suppressed" : ""
        }`;
        if (ribbon.highlighted) {
          return (
            <div key={ribbon.key} {...common} title={name}>
              <span
                data-testid="episode-ribbon-text"
                className="absolute right-0 bottom-full mb-1 whitespace-nowrap text-xs font-medium"
              >
                {highlightText}
              </span>
            </div>
          );
        }
        const href = ribbonHref?.(ribbon);
        if (!href) return <div key={ribbon.key} {...common} title={name} />;
        return (
          <Link
            key={ribbon.key}
            href={href}
            {...common}
            aria-label={`Open the ${name}`}
            title={name}
            className={`${common.className} pointer-events-auto hover:opacity-80 focus-visible:ring-2 focus-visible:ring-accent`}
          />
        );
      })}
    </div>
  );
}

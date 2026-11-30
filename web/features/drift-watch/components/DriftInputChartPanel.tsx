"use client";

import { useEffect, useId, useRef, useState } from "react";

import { DriftSeriesCharts } from "@/features/drift-watch/components/DriftSeriesCharts";
import type { DriftFocus } from "@/features/drift-watch/hooks/useDriftDeepLink";

/**
 * Collapsed by default; the series is fetched only once the panel is opened.
 * A deep link (`focus`) opens it and scrolls it into view, once per target:
 * the operator can still close it afterwards.
 */
export function DriftInputChartPanel({
  inputId,
  focus = null,
}: {
  readonly inputId: string;
  readonly focus?: DriftFocus | null;
}) {
  const [open, setOpen] = useState(focus !== null);
  const panelId = useId();
  const ref = useRef<HTMLDivElement>(null);
  const focusId = focus ? `${focus.inputId}|${focus.episodeKey ?? ""}` : null;

  useEffect(() => {
    if (focusId === null) return;
    setOpen(true);
    ref.current?.scrollIntoView?.({ behavior: "smooth", block: "start" });
  }, [focusId]);

  return (
    <div ref={ref} className="mt-2 w-full scroll-mt-4" data-testid="chart-panel">
      <button
        type="button"
        data-testid="chart-toggle"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((v) => !v)}
        className="text-sm font-medium text-accent hover:text-accent-hover"
      >
        {open ? "Hide chart" : "Chart"}
      </button>
      <div id={panelId} className="mt-2">
        {open ? <DriftSeriesCharts inputId={inputId} focus={focus} /> : null}
      </div>
    </div>
  );
}

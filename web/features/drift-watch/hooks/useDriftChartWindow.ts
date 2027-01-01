"use client";

import { parseAsString, useQueryStates } from "nuqs";
import { useCallback, useMemo } from "react";

import {
  CHART_WINDOW_KEYS,
  type ChartWindow,
  resolveWindow,
  toIsoHour,
} from "@/features/drift-watch/lib/driftChartWindow";

export interface DriftChartWindow {
  /** The window inside `year`; null while the year is unknown. */
  readonly window: ChartWindow | null;
  /** Write both window keys in one URL update, as whole-hour ISO values. */
  readonly setWindow: (win: ChartWindow) => void;
  /** Remove both window keys: the view falls back to the default window. */
  readonly reset: () => void;
}

const WINDOW_PARSERS = {
  [CHART_WINDOW_KEYS.from]: parseAsString,
  [CHART_WINDOW_KEYS.to]: parseAsString,
};

/**
 * The chart page's visible window in the URL (ADR-117 D2, D3): `chartFrom` and `chartTo`.
 * Reading never writes: the keys stay absent until the user moves the window.
 */
export function useDriftChartWindow(
  year: ChartWindow | null,
  focusMs: number | null,
): DriftChartWindow {
  const [state, setState] = useQueryStates(WINDOW_PARSERS);
  const fromIso = state[CHART_WINDOW_KEYS.from];
  const toIso = state[CHART_WINDOW_KEYS.to];
  const yearFrom = year?.fromMs ?? null;
  const yearTo = year?.toMs ?? null;

  const window = useMemo(() => {
    if (yearFrom == null || yearTo == null) return null;
    return resolveWindow(fromIso, toIso, { fromMs: yearFrom, toMs: yearTo }, focusMs);
  }, [fromIso, toIso, yearFrom, yearTo, focusMs]);

  const setWindow = useCallback(
    (win: ChartWindow) =>
      void setState({
        [CHART_WINDOW_KEYS.from]: toIsoHour(win.fromMs),
        [CHART_WINDOW_KEYS.to]: toIsoHour(win.toMs),
      }),
    [setState],
  );

  const reset = useCallback(
    () => void setState({ [CHART_WINDOW_KEYS.from]: null, [CHART_WINDOW_KEYS.to]: null }),
    [setState],
  );

  return { window, setWindow, reset };
}

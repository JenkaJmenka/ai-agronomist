"use client";

import { parseAsIsoDateTime, parseAsString, useQueryStates } from "nuqs";
import { useCallback, useEffect, useMemo } from "react";

import {
  activeOverviewPin,
  type OverviewPin,
  showDayValues,
  showPeriodValues,
} from "@/features/anomalies/lib/overviewPin";

export interface OverviewPinState {
  /** The active pin (ADR-093 D2), or null. */
  readonly pin: OverviewPin | null;
  /** Page window to the UTC day, overview pinned to the period — one URL update. */
  readonly showDay: (day: string, currentWindowStart: string, currentWindowEnd: string) => void;
  /** Page window back to the pinned period, pin removed — one URL update. */
  readonly showPeriod: () => void;
}

const PIN_PARAMS = {
  from: parseAsIsoDateTime,
  to: parseAsIsoDateTime,
  overviewFrom: parseAsString,
  overviewTo: parseAsString,
};

/**
 * ADR-093 D3: removes stale pin params (the D2 rule is false) with a history
 * replace. Called by the page body, so it runs in every view, and by
 * `useOverviewPin`.
 */
export function useStaleOverviewPinCleanup(): void {
  const [params, setParams] = useQueryStates(PIN_PARAMS);
  const { from, to, overviewFrom, overviewTo } = params;
  const hasStaleParams =
    (overviewFrom !== null || overviewTo !== null) &&
    activeOverviewPin({ from, to, overviewFrom, overviewTo }) === null;

  useEffect(() => {
    if (!hasStaleParams) return;
    void setParams({ overviewFrom: null, overviewTo: null }, { history: "replace" });
  }, [hasStaleParams, setParams]);
}

/**
 * URL-held overview pin (ADR-093 D1–D4). `from`/`to` use the same parsers as
 * `useDateRange`; the pinned strings stay strings so they round-trip exactly.
 * Stale pin params are removed by {@link useStaleOverviewPinCleanup}.
 */
export function useOverviewPin(): OverviewPinState {
  const [params, setParams] = useQueryStates(PIN_PARAMS);
  const { from, to, overviewFrom, overviewTo } = params;

  const pin = useMemo(
    () => activeOverviewPin({ from, to, overviewFrom, overviewTo }),
    [from, to, overviewFrom, overviewTo],
  );
  useStaleOverviewPinCleanup();

  const showDay = useCallback(
    (day: string, currentWindowStart: string, currentWindowEnd: string) => {
      void setParams(showDayValues(day, currentWindowStart, currentWindowEnd, pin));
    },
    [pin, setParams],
  );

  const showPeriod = useCallback(() => {
    if (pin === null) return;
    void setParams(showPeriodValues(pin));
  }, [pin, setParams]);

  return { pin, showDay, showPeriod };
}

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

/**
 * URL-held overview pin (ADR-093 D1–D4). `from`/`to` use the same parsers as
 * `useDateRange`; the pinned strings stay strings so they round-trip exactly.
 * Stale pin params (the rule is false) are removed with a history replace.
 */
export function useOverviewPin(): OverviewPinState {
  const [params, setParams] = useQueryStates({
    from: parseAsIsoDateTime,
    to: parseAsIsoDateTime,
    overviewFrom: parseAsString,
    overviewTo: parseAsString,
  });
  const { from, to, overviewFrom, overviewTo } = params;

  const pin = useMemo(
    () => activeOverviewPin({ from, to, overviewFrom, overviewTo }),
    [from, to, overviewFrom, overviewTo],
  );
  const hasStaleParams = pin === null && (overviewFrom !== null || overviewTo !== null);

  useEffect(() => {
    if (!hasStaleParams) return;
    void setParams({ overviewFrom: null, overviewTo: null }, { history: "replace" });
  }, [hasStaleParams, setParams]);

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

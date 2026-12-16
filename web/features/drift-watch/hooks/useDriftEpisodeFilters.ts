"use client";

import { parseAsString, parseAsStringLiteral, useQueryStates } from "nuqs";

import { DRIFT_SHOW_VALUES, type DriftShow } from "@/features/drift-watch/lib/driftEpisodeFilter";

export interface DriftEpisodeFilters {
  readonly show: DriftShow;
  readonly inputId: string | null;
  readonly setShow: (show: DriftShow) => void;
  readonly setInputId: (inputId: string | null) => void;
  readonly reset: () => void;
}

/** Episode table filters in the URL (ADR-088 D6): `driftShow` and `driftInput`. */
export function useDriftEpisodeFilters(): DriftEpisodeFilters {
  const [state, setState] = useQueryStates({
    driftShow: parseAsStringLiteral(DRIFT_SHOW_VALUES).withDefault("all"),
    driftInput: parseAsString,
  });
  return {
    show: state.driftShow,
    inputId: state.driftInput,
    // The defaults ('all', no input) remove their key from the URL.
    setShow: (show) => void setState({ driftShow: show === "all" ? null : show }),
    setInputId: (inputId) => void setState({ driftInput: inputId ? inputId : null }),
    reset: () => void setState({ driftShow: null, driftInput: null }),
  };
}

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

/** Episode table filters in the URL (ADR-088 D6, ADR-091 D1/D3): `driftShow` and `driftInput`. */
export function useDriftEpisodeFilters(): DriftEpisodeFilters {
  const [state, setState] = useQueryStates({
    driftShow: parseAsStringLiteral(DRIFT_SHOW_VALUES).withDefault("ongoing"),
    driftInput: parseAsString,
  });
  return {
    show: state.driftShow,
    inputId: state.driftInput,
    // The defaults ('ongoing', no input) remove their key from the URL.
    setShow: (show) => void setState({ driftShow: show === "ongoing" ? null : show }),
    setInputId: (inputId) => void setState({ driftInput: inputId ? inputId : null }),
    // Reset shows every episode: clearing both keys would land on the default 'ongoing' (ADR-091 D3).
    reset: () => void setState({ driftShow: "all", driftInput: null }),
  };
}

export type ViewMode = "graphical" | "table";

/** Table view sub-mode. Episodes lead: one row per event, not per 5-min sample. */
export type TableMode = "episodes" | "grouped";

/** Graphical view anomaly list. Episodes lead here too — this is the landing view. */
export type ChartMode = "episodes" | "samples";

/** True when the episode table (the only host of the explanation panel) is on screen. */
export function episodesVisible(
  view: ViewMode,
  chartMode: ChartMode,
  tableMode: TableMode,
): boolean {
  return view === "graphical" ? chartMode === "episodes" : tableMode === "episodes";
}

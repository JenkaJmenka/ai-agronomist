"use client";

import { useCallback, useMemo, useState } from "react";

import {
  applyTableView,
  EMPTY_TABLE_VIEW,
  filterOptions,
  isTableViewFiltered,
  type TableFilterOption,
  type TableViewConfig,
  type TableViewState,
  tableViewKey,
} from "@/components/ui/tableView";

export interface TableView<T> {
  readonly state: TableViewState;
  /** The filtered and sorted rows. */
  readonly rows: T[];
  /** Row count of the input, before filtering. */
  readonly totalCount: number;
  readonly isFiltered: boolean;
  /** Changes whenever sort, a filter or the search changes (page-reset dependency). */
  readonly viewKey: string;
  /** Options per filter definition key, counted over all input rows. */
  readonly options: Readonly<Record<string, TableFilterOption[]>>;
  /** `null` restores the default order; a key applies its option's first direction. */
  readonly setSort: (key: string | null) => void;
  /** Flips the direction; no-op while no sort is set. */
  readonly toggleSortDirection: () => void;
  /** `""` = all. */
  readonly setFilter: (key: string, value: string) => void;
  readonly setSearch: (text: string) => void;
  /** Resets filters and search; keeps the sort. */
  readonly clearFilters: () => void;
}

/**
 * Sort/filter/search state for one list (ADR-087 D2). State lives in React
 * component state, never in the URL (ADR-087 D5); it starts at
 * `EMPTY_TABLE_VIEW`.
 *
 * `config` MUST be a stable reference (a module constant): the memoised rows,
 * the options and the setters depend on it.
 */
export function useTableView<T>(rows: readonly T[], config: TableViewConfig<T>): TableView<T> {
  const [state, setState] = useState<TableViewState>(EMPTY_TABLE_VIEW);

  const viewRows = useMemo(() => applyTableView(rows, state, config), [rows, state, config]);

  const options = useMemo(() => {
    const byKey: Record<string, TableFilterOption[]> = {};
    for (const def of config.filters) {
      byKey[def.key] = filterOptions(rows, def, state.filters[def.key]);
    }
    return byKey;
  }, [rows, state.filters, config]);

  const setSort = useCallback(
    (key: string | null) => {
      if (key === null) {
        setState((prev) => (prev.sort === null ? prev : { ...prev, sort: null }));
        return;
      }
      const option = config.sortOptions.find((o) => o.key === key);
      if (!option) return;
      setState((prev) => ({ ...prev, sort: { key, direction: option.firstDirection } }));
    },
    [config],
  );

  const toggleSortDirection = useCallback(() => {
    setState((prev) => {
      if (prev.sort === null) return prev;
      const direction = prev.sort.direction === "asc" ? "desc" : "asc";
      return { ...prev, sort: { key: prev.sort.key, direction } };
    });
  }, []);

  const setFilter = useCallback((key: string, value: string) => {
    setState((prev) => ({ ...prev, filters: { ...prev.filters, [key]: value } }));
  }, []);

  const setSearch = useCallback((text: string) => {
    setState((prev) => ({ ...prev, search: text }));
  }, []);

  const clearFilters = useCallback(() => {
    setState((prev) => ({ ...prev, filters: EMPTY_TABLE_VIEW.filters, search: "" }));
  }, []);

  return {
    state,
    rows: viewRows,
    totalCount: rows.length,
    isFiltered: isTableViewFiltered(state, config),
    viewKey: tableViewKey(state, config),
    options,
    setSort,
    toggleSortDirection,
    setFilter,
    setSearch,
    clearFilters,
  };
}

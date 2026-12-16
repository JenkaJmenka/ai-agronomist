/**
 * Shared table sort/filter kit — the pure part (ADR-087 D2).
 *
 * Generic over the row type `T`; knows nothing about any domain. No React, no
 * DOM. `useTableView` holds a `TableViewState` and calls these functions; any
 * list (card list, `paginateItems`, `DataTable`) renders the result.
 *
 * Contract (pinned by `tableView.test.ts`):
 * - Filters are AND across keys, one value per key ("" / absent = all).
 * - Search is case-insensitive, trimmed, split on whitespace; every term must
 *   occur in the row's search text.
 * - Sort `null` keeps input order. Numbers compare numerically, strings with
 *   `localeCompare` (numeric, base sensitivity). `null` (and NaN) sorts last in
 *   both directions. Equal values keep input order. Input is never mutated.
 * - `isTableViewFiltered` and `tableViewKey` take the same config and ignore
 *   what `applyTableView` ignores: a filter key with no definition, a search
 *   when the config has no `searchText`, and a sort key with no sort option.
 */

export type SortDirection = "asc" | "desc";

export interface TableSort {
  readonly key: string;
  readonly direction: SortDirection;
}

export interface TableSortOption<T> {
  readonly key: string;
  readonly label: string;
  readonly value: (row: T) => number | string | null;
  /** Direction applied when this key is first chosen. */
  readonly firstDirection: SortDirection;
}

export interface TableFilterDef<T> {
  readonly key: string;
  readonly label: string;
  /** Label of the "no filter" choice. */
  readonly allLabel: string;
  readonly value: (row: T) => string;
  readonly optionLabel?: (value: string) => string;
  /** A closed set always listed first, in this order, even with count 0. */
  readonly fixedOptions?: readonly string[];
  readonly compareOptions?: (a: string, b: string) => number;
}

export interface TableFilterOption {
  readonly value: string;
  readonly label: string;
  readonly count: number;
}

export interface TableViewConfig<T> {
  readonly sortOptions: readonly TableSortOption<T>[];
  readonly filters: readonly TableFilterDef<T>[];
  readonly searchText?: (row: T) => string;
}

export interface TableViewState {
  readonly sort: TableSort | null;
  readonly filters: Readonly<Record<string, string>>;
  readonly search: string;
}

export const EMPTY_TABLE_VIEW: TableViewState = Object.freeze({
  sort: null,
  filters: Object.freeze({}),
  search: "",
});

const COLLATOR_OPTIONS: Intl.CollatorOptions = { numeric: true, sensitivity: "base" };

function compareText(a: string, b: string): number {
  return a.localeCompare(b, undefined, COLLATOR_OPTIONS);
}

type SortValue = number | string | null;

function normalise(value: SortValue): SortValue {
  return typeof value === "number" && Number.isNaN(value) ? null : value;
}

/** Compares two non-null values ascending. */
function compareValues(a: number | string, b: number | string): number {
  if (typeof a === "number" && typeof b === "number") {
    return a < b ? -1 : a > b ? 1 : 0;
  }
  return compareText(String(a), String(b));
}

function searchTerms(search: string): string[] {
  const trimmed = search.trim().toLowerCase();
  return trimmed === "" ? [] : trimmed.split(/\s+/);
}

function activeFilters<T>(
  state: TableViewState,
  config: TableViewConfig<T>,
): { def: TableFilterDef<T>; value: string }[] {
  const active: { def: TableFilterDef<T>; value: string }[] = [];
  for (const [key, value] of Object.entries(state.filters)) {
    if (value === "") continue;
    const def = config.filters.find((d) => d.key === key);
    if (def) active.push({ def, value });
  }
  return active;
}

/** Filters, searches and sorts `rows`; returns a new array, never mutates `rows`. */
export function applyTableView<T>(
  rows: readonly T[],
  state: TableViewState,
  config: TableViewConfig<T>,
): T[] {
  const filters = activeFilters(state, config);
  const terms = config.searchText ? searchTerms(state.search) : [];
  const searchText = config.searchText;

  const filtered = rows.filter((row) => {
    for (const { def, value } of filters) {
      if (def.value(row) !== value) return false;
    }
    if (terms.length > 0 && searchText) {
      const text = searchText(row).toLowerCase();
      return terms.every((term) => text.includes(term));
    }
    return true;
  });

  const sort = state.sort;
  if (sort === null) return filtered;
  const option = config.sortOptions.find((o) => o.key === sort.key);
  if (!option) return filtered;

  const sign = sort.direction === "desc" ? -1 : 1;
  const keyed = filtered.map((row, index) => ({
    row,
    index,
    value: normalise(option.value(row)),
  }));
  keyed.sort((a, b) => {
    if (a.value === null || b.value === null) {
      if (a.value === null && b.value !== null) return 1;
      if (b.value === null && a.value !== null) return -1;
      return a.index - b.index;
    }
    const cmp = compareValues(a.value, b.value) * sign;
    return cmp !== 0 ? cmp : a.index - b.index;
  });
  return keyed.map((entry) => entry.row);
}

/**
 * The options of one filter: distinct values over ALL `rows` with their counts.
 * Fixed options come first in their given order (count 0 allowed); a selected
 * value no longer present is appended with count 0.
 */
export function filterOptions<T>(
  rows: readonly T[],
  def: TableFilterDef<T>,
  selected?: string,
): TableFilterOption[] {
  const counts = new Map<string, number>();
  for (const row of rows) {
    const value = def.value(row);
    counts.set(value, (counts.get(value) ?? 0) + 1);
  }
  const labelOf = (value: string): string => def.optionLabel?.(value) ?? value;
  const toOption = (value: string): TableFilterOption => ({
    value,
    label: labelOf(value),
    count: counts.get(value) ?? 0,
  });

  const fixed = def.fixedOptions ?? [];
  const fixedSet = new Set(fixed);
  const compare =
    def.compareOptions ?? ((a: string, b: string) => compareText(labelOf(a), labelOf(b)));
  const rest = [...counts.keys()].filter((value) => !fixedSet.has(value)).sort(compare);

  const options = [...fixed.map(toOption), ...rest.map(toOption)];
  if (selected !== undefined && selected !== "" && !options.some((o) => o.value === selected)) {
    options.push({ value: selected, label: labelOf(selected), count: 0 });
  }
  return options;
}

/**
 * True when `applyTableView` with the same `config` would narrow the rows: a
 * non-empty value of a filter defined in `config.filters`, or a non-blank
 * search while `config.searchText` is set. A sort alone is not filtering.
 */
export function isTableViewFiltered<T>(state: TableViewState, config: TableViewConfig<T>): boolean {
  if (config.searchText !== undefined && state.search.trim() !== "") return true;
  return activeFilters(state, config).length > 0;
}

/**
 * A string equal for states that `applyTableView` treats alike under `config`;
 * independent of filter key order, and an empty filter value equals an absent
 * key. Filters without a definition, a search without `config.searchText` and
 * a sort key without a sort option are left out. Use it as a page-reset key.
 */
export function tableViewKey<T>(state: TableViewState, config: TableViewConfig<T>): string {
  const filters = activeFilters(state, config)
    .map(({ def, value }): [string, string] => [def.key, value])
    .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0));
  const sort =
    state.sort !== null && config.sortOptions.some((o) => o.key === state.sort?.key)
      ? state.sort
      : null;
  return JSON.stringify([
    sort?.key ?? null,
    sort?.direction ?? null,
    filters,
    config.searchText !== undefined ? state.search.trim() : "",
  ]);
}

/** The `aria-sort` value of a column header for `key`. */
export function ariaSortValue(
  sort: TableSort | null,
  key: string,
): "ascending" | "descending" | "none" {
  if (sort === null || sort.key !== key) return "none";
  return sort.direction === "asc" ? "ascending" : "descending";
}

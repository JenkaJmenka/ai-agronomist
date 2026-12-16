"use client";

import { useId } from "react";

import { Button } from "@/components/ui/Button";
import type { TableViewConfig } from "@/components/ui/tableView";
import type { TableView } from "@/components/ui/useTableView";

/** Same classes as the selects of `DateRangeControls` (ADR-087 D9), plus a focus ring. */
const CONTROL_CLASS =
  "h-8 rounded-[var(--radius-control)] border border-border-strong bg-bg-elevated px-2 text-sm text-text focus-visible:outline-2 focus-visible:outline-focus-ring";

interface TableViewBarProps<T> {
  readonly view: TableView<T>;
  readonly config: TableViewConfig<T>;
  /** Plural noun for the count and the group name, e.g. "items". */
  readonly rowLabel: string;
  /** Accessible name and placeholder of the search field; default `Search ${rowLabel}`. */
  readonly searchLabel?: string;
  /** Text of the "no sort" choice; default "Default order". */
  readonly defaultSortLabel?: string;
  /**
   * When true the toolbar's "Clear filters" button is not rendered, whatever
   * `view.isFiltered` says; for an adopter whose own empty state already offers
   * one (ADR-087 §7.1 N5). The count stays. Default false.
   */
  readonly hideClear?: boolean;
}

/**
 * The shared sort/filter toolbar (ADR-087 D2, D9). Presentational: all state
 * lives in the `useTableView` result passed in as `view`.
 */
export function TableViewBar<T>({
  view,
  config,
  rowLabel,
  searchLabel,
  defaultSortLabel = "Default order",
  hideClear = false,
}: TableViewBarProps<T>) {
  const sortSelectId = useId();
  const searchName = searchLabel ?? `Search ${rowLabel}`;
  const sort = view.state.sort;
  // While no sort is set the (disabled) button names no direction (ADR-087 §7.1 N4).
  const direction =
    sort === null
      ? { label: "Sort direction: none", glyph: "↕", text: "Direction" }
      : sort.direction === "desc"
        ? {
            label: "Sort direction: descending. Switch to ascending",
            glyph: "↓",
            text: "Descending",
          }
        : {
            label: "Sort direction: ascending. Switch to descending",
            glyph: "↑",
            text: "Ascending",
          };

  return (
    // biome-ignore lint/a11y/useSemanticElements: ADR-087 D9 / TSF-2 specify a div with role group; a fieldset brings UA border, padding and flex quirks and no legend is wanted.
    <div
      role="group"
      aria-label={`Sort and filter ${rowLabel}`}
      data-testid="table-view-bar"
      className="flex flex-wrap items-center gap-2 text-sm"
    >
      {config.searchText !== undefined && (
        <input
          type="search"
          aria-label={searchName}
          placeholder={searchName}
          value={view.state.search}
          onChange={(event) => view.setSearch(event.target.value)}
          data-testid="table-view-search"
          className={CONTROL_CLASS}
        />
      )}

      {config.filters.map((def) => (
        <select
          key={def.key}
          aria-label={def.label}
          data-testid={`table-view-filter-${def.key}`}
          value={view.state.filters[def.key] ?? ""}
          onChange={(event) => view.setFilter(def.key, event.target.value)}
          className={CONTROL_CLASS}
        >
          <option value="">{def.allLabel}</option>
          {(view.options[def.key] ?? []).map((option) => (
            <option key={option.value} value={option.value}>
              {`${option.label} (${option.count})`}
            </option>
          ))}
        </select>
      ))}

      {config.sortOptions.length > 0 && (
        <span className="inline-flex items-center gap-2">
          <label htmlFor={sortSelectId} className="text-text-muted">
            Sort by
          </label>
          <select
            id={sortSelectId}
            data-testid="table-view-sort"
            value={sort?.key ?? ""}
            onChange={(event) => {
              const value = event.target.value;
              view.setSort(value === "" ? null : value);
            }}
            className={CONTROL_CLASS}
          >
            <option value="">{defaultSortLabel}</option>
            {config.sortOptions.map((option) => (
              <option key={option.key} value={option.key}>
                {option.label}
              </option>
            ))}
          </select>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            data-testid="table-view-sort-direction"
            aria-label={direction.label}
            disabled={sort === null}
            onClick={view.toggleSortDirection}
          >
            <span aria-hidden="true">{direction.glyph}</span>
            <span aria-hidden="true">{direction.text}</span>
          </Button>
        </span>
      )}

      {view.isFiltered && !hideClear && (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          data-testid="table-view-clear"
          onClick={view.clearFilters}
        >
          Clear filters
        </Button>
      )}

      <span role="status" data-testid="table-view-count" className="text-text-muted tabular-nums">
        {view.isFiltered
          ? `${view.rows.length.toLocaleString()} of ${view.totalCount.toLocaleString()} ${rowLabel}`
          : ""}
      </span>
    </div>
  );
}

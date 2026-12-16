import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import type { TableViewConfig } from "@/components/ui/tableView";
import { useTableView } from "@/components/ui/useTableView";

interface Item {
  readonly id: string;
  readonly name: string;
  readonly size: number;
  readonly group: string;
}

const ROWS: readonly Item[] = [
  { id: "a", name: "alpha", size: 2, group: "north" },
  { id: "b", name: "bravo", size: 5, group: "south" },
  { id: "c", name: "charlie", size: 1, group: "north" },
];

const CONFIG: TableViewConfig<Item> = {
  sortOptions: [
    { key: "size", label: "Size", value: (row) => row.size, firstDirection: "desc" },
    { key: "name", label: "Name", value: (row) => row.name, firstDirection: "asc" },
  ],
  filters: [{ key: "group", label: "Group", allLabel: "All groups", value: (row) => row.group }],
  searchText: (row) => row.name,
};

afterEach(cleanup);

const ids = (rows: readonly Item[]): string[] => rows.map((row) => row.id);

describe("useTableView", () => {
  it("starts unfiltered in input order", () => {
    const { result } = renderHook(() => useTableView(ROWS, CONFIG));
    expect(ids(result.current.rows)).toEqual(["a", "b", "c"]);
    expect(result.current.state.sort).toBeNull();
    expect(result.current.isFiltered).toBe(false);
    expect(result.current.totalCount).toBe(3);
    expect(result.current.options.group?.map((o) => [o.value, o.count])).toEqual([
      ["north", 2],
      ["south", 1],
    ]);
  });

  it("setSort applies the first direction of the option and toggleSortDirection flips it", () => {
    const { result } = renderHook(() => useTableView(ROWS, CONFIG));
    const { setSort, toggleSortDirection } = result.current;

    act(() => result.current.toggleSortDirection());
    expect(result.current.state.sort).toBeNull();

    act(() => result.current.setSort("size"));
    expect(result.current.state.sort).toEqual({ key: "size", direction: "desc" });
    expect(ids(result.current.rows)).toEqual(["b", "a", "c"]);

    act(() => result.current.toggleSortDirection());
    expect(result.current.state.sort).toEqual({ key: "size", direction: "asc" });
    expect(ids(result.current.rows)).toEqual(["c", "a", "b"]);

    act(() => result.current.setSort("name"));
    expect(result.current.state.sort).toEqual({ key: "name", direction: "asc" });

    act(() => result.current.setSort("unknown"));
    expect(result.current.state.sort).toEqual({ key: "name", direction: "asc" });

    // Setters are stable callbacks.
    expect(result.current.setSort).toBe(setSort);
    expect(result.current.toggleSortDirection).toBe(toggleSortDirection);
  });

  it("setSort(null) restores the default order", () => {
    const { result } = renderHook(() => useTableView(ROWS, CONFIG));
    act(() => result.current.setSort("size"));
    expect(ids(result.current.rows)).toEqual(["b", "a", "c"]);
    act(() => result.current.setSort(null));
    expect(result.current.state.sort).toBeNull();
    expect(ids(result.current.rows)).toEqual(["a", "b", "c"]);
  });

  it("setFilter narrows rows and updates viewKey", () => {
    const { result } = renderHook(() => useTableView(ROWS, CONFIG));
    const before = result.current.viewKey;
    const { setFilter } = result.current;
    act(() => result.current.setFilter("group", "north"));
    expect(ids(result.current.rows)).toEqual(["a", "c"]);
    expect(result.current.totalCount).toBe(3);
    expect(result.current.isFiltered).toBe(true);
    expect(result.current.viewKey).not.toBe(before);
    expect(result.current.setFilter).toBe(setFilter);

    act(() => result.current.setFilter("group", ""));
    expect(ids(result.current.rows)).toEqual(["a", "b", "c"]);
    expect(result.current.viewKey).toBe(before);
  });

  it("clearFilters resets filters and search and keeps the sort", () => {
    const { result } = renderHook(() => useTableView(ROWS, CONFIG));
    act(() => {
      result.current.setSort("size");
      result.current.setFilter("group", "north");
      result.current.setSearch("CHAR");
    });
    expect(ids(result.current.rows)).toEqual(["c"]);
    expect(result.current.isFiltered).toBe(true);

    act(() => result.current.clearFilters());
    expect(result.current.state.filters).toEqual({});
    expect(result.current.state.search).toBe("");
    expect(result.current.isFiltered).toBe(false);
    expect(result.current.state.sort).toEqual({ key: "size", direction: "desc" });
    expect(ids(result.current.rows)).toEqual(["b", "a", "c"]);
  });

  it("options follow the rows passed in", () => {
    const { result, rerender } = renderHook(({ rows }) => useTableView(rows, CONFIG), {
      initialProps: { rows: ROWS },
    });
    expect(result.current.options.group?.map((o) => o.value)).toEqual(["north", "south"]);

    const next: readonly Item[] = [...ROWS, { id: "d", name: "delta", size: 9, group: "east" }];
    rerender({ rows: next });
    expect(result.current.options.group?.map((o) => o.value)).toEqual(["east", "north", "south"]);
    expect(result.current.totalCount).toBe(4);
    expect(ids(result.current.rows)).toEqual(["a", "b", "c", "d"]);
  });

  it("setFilter on an unknown key leaves isFiltered and viewKey unchanged", () => {
    const { result } = renderHook(() => useTableView(ROWS, CONFIG));
    const before = result.current.viewKey;
    act(() => result.current.setFilter("nope", "x"));
    expect(ids(result.current.rows)).toEqual(["a", "b", "c"]);
    expect(result.current.isFiltered).toBe(false);
    expect(result.current.viewKey).toBe(before);
  });
});

import { describe, expect, it } from "vitest";

import {
  applyTableView,
  ariaSortValue,
  EMPTY_TABLE_VIEW,
  filterOptions,
  isTableViewFiltered,
  type TableFilterDef,
  type TableViewConfig,
  type TableViewState,
  tableViewKey,
} from "@/components/ui/tableView";

interface Item {
  readonly id: string;
  readonly name: string;
  readonly size: number | null;
  readonly group: string;
  readonly color: string;
}

const ROWS: readonly Item[] = [
  { id: "a", name: "Item10", size: 3, group: "north", color: "red" },
  { id: "b", name: "item2", size: 10, group: "south", color: "blue" },
  { id: "c", name: "Apple pie", size: null, group: "north", color: "blue" },
  { id: "d", name: "banana Split", size: 1, group: "east", color: "red" },
  { id: "e", name: "cherry", size: 20, group: "south", color: "red" },
];

const GROUP_FILTER: TableFilterDef<Item> = {
  key: "group",
  label: "Group",
  allLabel: "All groups",
  value: (row) => row.group,
};

const CONFIG: TableViewConfig<Item> = {
  sortOptions: [
    { key: "size", label: "Size", value: (row) => row.size, firstDirection: "desc" },
    { key: "name", label: "Name", value: (row) => row.name, firstDirection: "asc" },
  ],
  filters: [
    GROUP_FILTER,
    { key: "color", label: "Color", allLabel: "All colors", value: (row) => row.color },
  ],
  searchText: (row) => `${row.name} ${row.group}`,
};

function view(partial: Partial<TableViewState>): TableViewState {
  return { ...EMPTY_TABLE_VIEW, ...partial };
}

const ids = (rows: readonly Item[]): string[] => rows.map((row) => row.id);

describe("applyTableView", () => {
  it("keeps input order when no sort is set", () => {
    expect(ids(applyTableView(ROWS, EMPTY_TABLE_VIEW, CONFIG))).toEqual(["a", "b", "c", "d", "e"]);
    const unknown = view({ sort: { key: "nope", direction: "asc" } });
    expect(ids(applyTableView(ROWS, unknown, CONFIG))).toEqual(["a", "b", "c", "d", "e"]);
  });

  it("sorts numbers numerically in both directions", () => {
    const rows = ROWS.filter((row) => row.size !== null);
    const asc = applyTableView(rows, view({ sort: { key: "size", direction: "asc" } }), CONFIG);
    // Numeric, not lexicographic: 1, 3, 10, 20 (a string sort would give 1, 10, 20, 3).
    expect(asc.map((row) => row.size)).toEqual([1, 3, 10, 20]);
    const desc = applyTableView(rows, view({ sort: { key: "size", direction: "desc" } }), CONFIG);
    expect(desc.map((row) => row.size)).toEqual([20, 10, 3, 1]);
  });

  it("sorts strings case-insensitively with numeric collation", () => {
    const asc = applyTableView(ROWS, view({ sort: { key: "name", direction: "asc" } }), CONFIG);
    expect(asc.map((row) => row.name)).toEqual([
      "Apple pie",
      "banana Split",
      "cherry",
      "item2",
      "Item10",
    ]);
    const desc = applyTableView(ROWS, view({ sort: { key: "name", direction: "desc" } }), CONFIG);
    expect(desc.map((row) => row.name)).toEqual([
      "Item10",
      "item2",
      "cherry",
      "banana Split",
      "Apple pie",
    ]);
  });

  it("puts null values last in both directions", () => {
    const rows: Item[] = [
      { id: "n1", name: "x", size: null, group: "g", color: "c" },
      { id: "p", name: "x", size: 5, group: "g", color: "c" },
      { id: "n2", name: "x", size: Number.NaN, group: "g", color: "c" },
      { id: "q", name: "x", size: -2, group: "g", color: "c" },
    ];
    const asc = applyTableView(rows, view({ sort: { key: "size", direction: "asc" } }), CONFIG);
    expect(ids(asc)).toEqual(["q", "p", "n1", "n2"]);
    const desc = applyTableView(rows, view({ sort: { key: "size", direction: "desc" } }), CONFIG);
    expect(ids(desc)).toEqual(["p", "q", "n1", "n2"]);
  });

  it("keeps input order for equal values", () => {
    const rows: Item[] = [
      { id: "x1", name: "same", size: 2, group: "g", color: "c" },
      { id: "y", name: "other", size: 1, group: "g", color: "c" },
      { id: "x2", name: "SAME", size: 2, group: "g", color: "c" },
      { id: "x3", name: "same", size: 2, group: "g", color: "c" },
      { id: "z", name: "zzz", size: 3, group: "g", color: "c" },
    ];
    const asc = applyTableView(rows, view({ sort: { key: "size", direction: "asc" } }), CONFIG);
    expect(ids(asc)).toEqual(["y", "x1", "x2", "x3", "z"]);
    const desc = applyTableView(rows, view({ sort: { key: "size", direction: "desc" } }), CONFIG);
    expect(ids(desc)).toEqual(["z", "x1", "x2", "x3", "y"]);
    const byName = applyTableView(rows, view({ sort: { key: "name", direction: "desc" } }), CONFIG);
    expect(ids(byName)).toEqual(["z", "x1", "x2", "x3", "y"]);
  });

  it("does not mutate the input rows", () => {
    const rows = [...ROWS];
    const before = [...rows];
    const result = applyTableView(rows, view({ sort: { key: "size", direction: "asc" } }), CONFIG);
    expect(rows).toEqual(before);
    expect(ids(rows)).toEqual(["a", "b", "c", "d", "e"]);
    expect(result).not.toBe(rows);
    const unsorted = applyTableView(rows, EMPTY_TABLE_VIEW, CONFIG);
    expect(unsorted).not.toBe(rows);
  });

  it("combines filters with AND", () => {
    const state = view({ filters: { group: "north", color: "red" } });
    expect(ids(applyTableView(ROWS, state, CONFIG))).toEqual(["a"]);
    const south = view({ filters: { group: "south", color: "blue" } });
    expect(ids(applyTableView(ROWS, south, CONFIG))).toEqual(["b"]);
  });

  it("ignores an empty filter value and an unknown filter key", () => {
    const state = view({ filters: { group: "", unknown: "zzz", color: "blue" } });
    expect(ids(applyTableView(ROWS, state, CONFIG))).toEqual(["b", "c"]);
  });

  it("search is case-insensitive and needs every term", () => {
    expect(ids(applyTableView(ROWS, view({ search: "ITEM" }), CONFIG))).toEqual(["a", "b"]);
    // "item" alone matches a and b; "south" alone matches b and e; together only b.
    expect(ids(applyTableView(ROWS, view({ search: "  Item   SOUTH " }), CONFIG))).toEqual(["b"]);
    expect(ids(applyTableView(ROWS, view({ search: "item missing" }), CONFIG))).toEqual([]);
  });

  it("a blank search matches every row", () => {
    expect(ids(applyTableView(ROWS, view({ search: "   " }), CONFIG))).toEqual([
      "a",
      "b",
      "c",
      "d",
      "e",
    ]);
    const noSearchText: TableViewConfig<Item> = { sortOptions: [], filters: [] };
    expect(ids(applyTableView(ROWS, view({ search: "item" }), noSearchText))).toHaveLength(5);
  });

  it("filters before sorting", () => {
    const state = view({ sort: { key: "size", direction: "desc" }, filters: { group: "north" } });
    const result = applyTableView(ROWS, state, CONFIG);
    // e (size 20) has the top value but is in "south": absent.
    expect(ids(result)).toEqual(["a", "c"]);
    expect(ids(result)).not.toContain("e");
  });
});

describe("filterOptions", () => {
  it("filterOptions counts each distinct value over all rows", () => {
    expect(filterOptions(ROWS, GROUP_FILTER)).toEqual([
      { value: "east", label: "east", count: 1 },
      { value: "north", label: "north", count: 2 },
      { value: "south", label: "south", count: 2 },
    ]);
    const labelled: TableFilterDef<Item> = {
      ...GROUP_FILTER,
      optionLabel: (value) => ({ north: "Zulu", south: "Alpha", east: "Mike" })[value] ?? value,
    };
    expect(filterOptions(ROWS, labelled).map((o) => o.label)).toEqual(["Alpha", "Mike", "Zulu"]);
  });

  it("filterOptions lists fixed options in the given order, with zero counts", () => {
    const def: TableFilterDef<Item> = { ...GROUP_FILTER, fixedOptions: ["west", "south", "north"] };
    expect(filterOptions(ROWS, def)).toEqual([
      { value: "west", label: "west", count: 0 },
      { value: "south", label: "south", count: 2 },
      { value: "north", label: "north", count: 2 },
      { value: "east", label: "east", count: 1 },
    ]);
  });

  it("filterOptions keeps a selected value that no longer occurs", () => {
    const options = filterOptions(ROWS, GROUP_FILTER, "gone");
    expect(options.at(-1)).toEqual({ value: "gone", label: "gone", count: 0 });
    expect(options).toHaveLength(4);
    expect(filterOptions(ROWS, GROUP_FILTER, "north")).toHaveLength(3);
    expect(filterOptions(ROWS, GROUP_FILTER, "")).toHaveLength(3);
  });

  it("filterOptions uses the custom comparator", () => {
    const def: TableFilterDef<Item> = {
      ...GROUP_FILTER,
      compareOptions: (a, b) => b.localeCompare(a),
    };
    expect(filterOptions(ROWS, def).map((o) => o.value)).toEqual(["south", "north", "east"]);
  });
});

describe("state helpers", () => {
  it("isTableViewFiltered ignores the sort", () => {
    expect(isTableViewFiltered(EMPTY_TABLE_VIEW, CONFIG)).toBe(false);
    expect(isTableViewFiltered(view({ sort: { key: "size", direction: "asc" } }), CONFIG)).toBe(
      false,
    );
    expect(isTableViewFiltered(view({ filters: { group: "" }, search: "  " }), CONFIG)).toBe(false);
    expect(isTableViewFiltered(view({ filters: { group: "north" } }), CONFIG)).toBe(true);
    expect(isTableViewFiltered(view({ search: " x " }), CONFIG)).toBe(true);
  });

  it("tableViewKey changes with sort, direction, filter and search and ignores key order", () => {
    const base = tableViewKey(EMPTY_TABLE_VIEW, CONFIG);
    const asc = tableViewKey(view({ sort: { key: "size", direction: "asc" } }), CONFIG);
    const desc = tableViewKey(view({ sort: { key: "size", direction: "desc" } }), CONFIG);
    const other = tableViewKey(view({ sort: { key: "name", direction: "asc" } }), CONFIG);
    const filtered = tableViewKey(view({ filters: { group: "north" } }), CONFIG);
    const filtered2 = tableViewKey(view({ filters: { group: "south" } }), CONFIG);
    const searched = tableViewKey(view({ search: "abc" }), CONFIG);
    const all = [base, asc, desc, other, filtered, filtered2, searched];
    expect(new Set(all).size).toBe(all.length);

    expect(tableViewKey(view({ filters: { group: "north", color: "red" } }), CONFIG)).toBe(
      tableViewKey(view({ filters: { color: "red", group: "north" } }), CONFIG),
    );
    expect(tableViewKey(view({ filters: { group: "" } }), CONFIG)).toBe(base);
    expect(tableViewKey(view({ search: "  abc " }), CONFIG)).toBe(searched);
  });

  it("isTableViewFiltered and tableViewKey ignore what applyTableView ignores", () => {
    const base = tableViewKey(EMPTY_TABLE_VIEW, CONFIG);

    const unknownFilter = view({ filters: { unknown: "zzz" } });
    expect(ids(applyTableView(ROWS, unknownFilter, CONFIG))).toEqual(ids(ROWS));
    expect(isTableViewFiltered(unknownFilter, CONFIG)).toBe(false);
    expect(tableViewKey(unknownFilter, CONFIG)).toBe(base);

    const noSearchConfig: TableViewConfig<Item> = {
      sortOptions: CONFIG.sortOptions,
      filters: CONFIG.filters,
    };
    const searched = view({ search: " x " });
    expect(ids(applyTableView(ROWS, searched, noSearchConfig))).toEqual(ids(ROWS));
    expect(isTableViewFiltered(searched, noSearchConfig)).toBe(false);
    expect(tableViewKey(searched, noSearchConfig)).toBe(
      tableViewKey(EMPTY_TABLE_VIEW, noSearchConfig),
    );

    const unknownSort = view({ sort: { key: "nope", direction: "asc" } });
    expect(tableViewKey(unknownSort, CONFIG)).toBe(base);

    const defined = view({ filters: { unknown: "zzz", group: "north" } });
    expect(isTableViewFiltered(defined, CONFIG)).toBe(true);
    expect(tableViewKey(defined, CONFIG)).toBe(
      tableViewKey(view({ filters: { group: "north" } }), CONFIG),
    );
    expect(tableViewKey(defined, CONFIG)).not.toBe(base);
    expect(isTableViewFiltered(searched, CONFIG)).toBe(true);
    expect(tableViewKey(searched, CONFIG)).not.toBe(base);
  });

  it("ariaSortValue names the direction only for the sorted key", () => {
    expect(ariaSortValue(null, "size")).toBe("none");
    expect(ariaSortValue({ key: "size", direction: "asc" }, "size")).toBe("ascending");
    expect(ariaSortValue({ key: "size", direction: "desc" }, "size")).toBe("descending");
    expect(ariaSortValue({ key: "size", direction: "desc" }, "name")).toBe("none");
  });
});

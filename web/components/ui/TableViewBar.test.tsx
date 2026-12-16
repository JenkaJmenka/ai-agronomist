import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { TableViewBar } from "@/components/ui/TableViewBar";
import type { TableViewConfig } from "@/components/ui/tableView";
import { useTableView } from "@/components/ui/useTableView";

interface Thing {
  readonly id: string;
  readonly name: string;
  readonly kind: string;
  readonly zone: string;
  readonly size: number;
}

const ROWS: readonly Thing[] = [
  { id: "t1", name: "copper kettle", kind: "metal", zone: "east", size: 3 },
  { id: "t2", name: "oak table", kind: "wood", zone: "west", size: 9 },
  { id: "t3", name: "tin cup", kind: "metal", zone: "west", size: 1 },
  { id: "t4", name: "pine shelf", kind: "wood", zone: "east", size: 5 },
  { id: "t5", name: "iron pan", kind: "metal", zone: "north", size: 4 },
];

const CONFIG: TableViewConfig<Thing> = {
  sortOptions: [
    { key: "size", label: "Size", value: (row) => row.size, firstDirection: "desc" },
    { key: "name", label: "Name", value: (row) => row.name, firstDirection: "asc" },
  ],
  filters: [
    { key: "kind", label: "Kind", allLabel: "All kinds", value: (row) => row.kind },
    { key: "zone", label: "Zone", allLabel: "All zones", value: (row) => row.zone },
  ],
  searchText: (row) => row.name,
};

const NO_SEARCH: TableViewConfig<Thing> = {
  sortOptions: CONFIG.sortOptions,
  filters: CONFIG.filters,
};
const NO_SORT: TableViewConfig<Thing> = {
  sortOptions: [],
  filters: CONFIG.filters,
  searchText: CONFIG.searchText,
};

function Harness({
  config = CONFIG,
  hideClear,
}: {
  readonly config?: TableViewConfig<Thing>;
  readonly hideClear?: boolean;
}) {
  const view = useTableView(ROWS, config);
  return (
    <>
      <TableViewBar view={view} config={config} rowLabel="things" hideClear={hideClear} />
      <ol data-testid="row-ids">
        {view.rows.map((row) => (
          <li key={row.id}>{row.id}</li>
        ))}
      </ol>
    </>
  );
}

afterEach(cleanup);

const rowIds = (): string[] =>
  within(screen.getByTestId("row-ids"))
    .queryAllByRole("listitem")
    .map((item) => item.textContent ?? "");

const optionTexts = (select: HTMLElement): string[] =>
  Array.from((select as HTMLSelectElement).options).map((option) => option.textContent ?? "");

const ASC_NAME = "Sort direction: ascending. Switch to descending";
const DESC_NAME = "Sort direction: descending. Switch to ascending";
const NONE_NAME = "Sort direction: none";

describe("TableViewBar", () => {
  it("names every control", () => {
    render(<Harness />);
    const group = screen.getByRole("group", { name: "Sort and filter things" });
    expect(within(group).getByRole("searchbox", { name: "Search things" })).toHaveProperty(
      "placeholder",
      "Search things",
    );
    expect(within(group).getByRole("combobox", { name: "Kind" })).toBe(
      screen.getByTestId("table-view-filter-kind"),
    );
    expect(within(group).getByRole("combobox", { name: "Zone" })).toBe(
      screen.getByTestId("table-view-filter-zone"),
    );
    expect(within(group).getByRole("combobox", { name: "Sort by" })).toBe(
      screen.getByTestId("table-view-sort"),
    );
    expect(within(group).getByRole("button", { name: NONE_NAME })).toBe(
      screen.getByTestId("table-view-sort-direction"),
    );
  });

  it("lists each filter option with its count after the all option", () => {
    render(<Harness />);
    const kind = screen.getByTestId("table-view-filter-kind") as HTMLSelectElement;
    expect(optionTexts(kind)).toEqual(["All kinds", "metal (3)", "wood (2)"]);
    expect(Array.from(kind.options).map((o) => o.value)).toEqual(["", "metal", "wood"]);
    expect(optionTexts(screen.getByTestId("table-view-filter-zone"))).toEqual([
      "All zones",
      "east (2)",
      "north (1)",
      "west (2)",
    ]);
  });

  it("choosing a filter value narrows the rows and shows m of n", () => {
    render(<Harness />);
    fireEvent.change(screen.getByTestId("table-view-filter-kind"), { target: { value: "wood" } });
    expect(rowIds()).toEqual(["t2", "t4"]);
    expect((screen.getByTestId("table-view-filter-kind") as HTMLSelectElement).value).toBe("wood");
    expect(screen.getByTestId("table-view-count").textContent).toBe("2 of 5 things");
    fireEvent.change(screen.getByTestId("table-view-filter-zone"), { target: { value: "east" } });
    expect(rowIds()).toEqual(["t4"]);
    expect(screen.getByTestId("table-view-count").textContent).toBe("1 of 5 things");
  });

  it("typing in the search narrows the rows", () => {
    render(<Harness />);
    const search = screen.getByTestId("table-view-search") as HTMLInputElement;
    fireEvent.change(search, { target: { value: "TA" } });
    expect(search.value).toBe("TA");
    expect(rowIds()).toEqual(["t2"]);
    expect(screen.getByTestId("table-view-count").textContent).toBe("1 of 5 things");
  });

  it("the count element exists and is empty while nothing is filtered", () => {
    render(<Harness />);
    const count = screen.getByRole("status");
    expect(count).toBe(screen.getByTestId("table-view-count"));
    expect(count.textContent).toBe("");
    fireEvent.change(screen.getByTestId("table-view-sort"), { target: { value: "size" } });
    expect(screen.getByTestId("table-view-count").textContent).toBe("");
    expect(rowIds()).toHaveLength(5);
  });

  it("Clear filters appears only when filtered and resets filters and search but not the sort", () => {
    render(<Harness />);
    expect(screen.queryByTestId("table-view-clear")).toBeNull();
    fireEvent.change(screen.getByTestId("table-view-sort"), { target: { value: "size" } });
    expect(screen.queryByTestId("table-view-clear")).toBeNull();
    fireEvent.change(screen.getByTestId("table-view-filter-kind"), { target: { value: "metal" } });
    fireEvent.change(screen.getByTestId("table-view-search"), { target: { value: "n" } });
    expect(rowIds()).toEqual(["t5", "t3"]);
    const clear = screen.getByRole("button", { name: "Clear filters" });
    expect(clear).toBe(screen.getByTestId("table-view-clear"));

    fireEvent.click(clear);
    expect(screen.queryByTestId("table-view-clear")).toBeNull();
    expect((screen.getByTestId("table-view-filter-kind") as HTMLSelectElement).value).toBe("");
    expect((screen.getByTestId("table-view-search") as HTMLInputElement).value).toBe("");
    expect((screen.getByTestId("table-view-sort") as HTMLSelectElement).value).toBe("size");
    expect(rowIds()).toEqual(["t2", "t4", "t5", "t1", "t3"]);
    expect(screen.getByTestId("table-view-count").textContent).toBe("");
  });

  it("the direction button is disabled in the default order", () => {
    render(<Harness />);
    const button = screen.getByTestId("table-view-sort-direction") as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    fireEvent.click(button);
    expect(rowIds()).toEqual(["t1", "t2", "t3", "t4", "t5"]);
    fireEvent.change(screen.getByTestId("table-view-sort"), { target: { value: "name" } });
    expect((screen.getByTestId("table-view-sort-direction") as HTMLButtonElement).disabled).toBe(
      false,
    );
  });

  it("choosing a sort key applies its first direction and the button flips it, renaming itself", () => {
    render(<Harness />);
    fireEvent.change(screen.getByTestId("table-view-sort"), { target: { value: "size" } });
    expect(rowIds()).toEqual(["t2", "t4", "t5", "t1", "t3"]);
    const button = screen.getByRole("button", { name: DESC_NAME });

    fireEvent.click(button);
    expect(rowIds()).toEqual(["t3", "t1", "t5", "t4", "t2"]);
    expect(screen.getByTestId("table-view-sort-direction").getAttribute("aria-label")).toBe(
      ASC_NAME,
    );
    expect(screen.queryByRole("button", { name: DESC_NAME })).toBeNull();

    fireEvent.change(screen.getByTestId("table-view-sort"), { target: { value: "name" } });
    expect(rowIds()).toEqual(["t1", "t5", "t2", "t4", "t3"]);
    expect(screen.getByTestId("table-view-sort-direction").getAttribute("aria-label")).toBe(
      ASC_NAME,
    );
  });

  it("choosing the default order restores the input order", () => {
    render(<Harness />);
    const sort = screen.getByTestId("table-view-sort") as HTMLSelectElement;
    expect(optionTexts(sort)).toEqual(["Default order", "Size", "Name"]);
    fireEvent.change(sort, { target: { value: "name" } });
    expect(rowIds()).toEqual(["t1", "t5", "t2", "t4", "t3"]);
    fireEvent.change(sort, { target: { value: "" } });
    expect(sort.value).toBe("");
    expect(rowIds()).toEqual(["t1", "t2", "t3", "t4", "t5"]);
    expect((screen.getByTestId("table-view-sort-direction") as HTMLButtonElement).disabled).toBe(
      true,
    );
  });

  it("renders no search field when the config has no searchText", () => {
    render(<Harness config={NO_SEARCH} />);
    expect(screen.queryByTestId("table-view-search")).toBeNull();
    expect(screen.queryByRole("searchbox")).toBeNull();
    expect(screen.getByTestId("table-view-filter-kind")).not.toBeNull();
  });

  it("renders no sort controls when the config has no sort options", () => {
    render(<Harness config={NO_SORT} />);
    expect(screen.queryByTestId("table-view-sort")).toBeNull();
    expect(screen.queryByTestId("table-view-sort-direction")).toBeNull();
    expect(screen.queryByText("Sort by")).toBeNull();
    expect(screen.getByTestId("table-view-search")).not.toBeNull();
  });

  it("the disabled direction button names no direction", () => {
    render(<Harness />);
    const button = screen.getByTestId("table-view-sort-direction") as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    expect(button.getAttribute("aria-label")).toBe(NONE_NAME);
    expect(screen.getByRole("button", { name: NONE_NAME })).toBe(button);
    expect(button.textContent).toContain("Direction");
    expect(button.textContent).toContain("↕");
    expect(button.textContent).not.toContain("Ascending");
    expect(button.textContent).not.toContain("Descending");

    fireEvent.change(screen.getByTestId("table-view-sort"), { target: { value: "name" } });
    expect(screen.getByRole("button", { name: ASC_NAME })).toBe(
      screen.getByTestId("table-view-sort-direction"),
    );
    expect(screen.getByTestId("table-view-sort-direction").textContent).toContain("Ascending");
    expect(screen.queryByRole("button", { name: NONE_NAME })).toBeNull();
  });

  it("hideClear removes the clear button while filtered", () => {
    render(<Harness hideClear />);
    fireEvent.change(screen.getByTestId("table-view-filter-kind"), { target: { value: "wood" } });
    expect(rowIds()).toEqual(["t2", "t4"]);
    expect(screen.queryByTestId("table-view-clear")).toBeNull();
    expect(screen.queryByRole("button", { name: "Clear filters" })).toBeNull();
    expect(screen.getByTestId("table-view-count").textContent).toBe("2 of 5 things");
    cleanup();

    render(<Harness hideClear={false} />);
    fireEvent.change(screen.getByTestId("table-view-filter-kind"), { target: { value: "wood" } });
    expect(screen.getByTestId("table-view-clear")).toBeTruthy();
    expect(screen.getByTestId("table-view-count").textContent).toBe("2 of 5 things");
  });
});

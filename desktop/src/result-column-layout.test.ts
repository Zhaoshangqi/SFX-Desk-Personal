import { describe, expect, it } from "vitest";
import {
  equalizeResultColumnPair,
  reconcileResultColumnLayout,
  resizeResultColumnPair,
  resultColumnBudget,
  resultColumnScore,
  resultColumnWeight,
  type ResultColumnDescriptor,
} from "./result-column-layout";

const columns: readonly ResultColumnDescriptor[] = Object.freeze([
  Object.freeze({ id: "main", name: "主栏", pinned: false, collapsed: false }),
  Object.freeze({ id: "door", name: "门声", pinned: false, collapsed: false }),
  Object.freeze({ id: "metal", name: "金属", pinned: true, collapsed: false }),
  Object.freeze({ id: "wind", name: "风声", pinned: false, collapsed: false }),
]);

describe("result column geometry", () => {
  it.each([[0, 1], [299, 1], [300, 1], [599, 1], [600, 2], [1199, 3], [1200, 4], [3000, 10]])(
    "budgets width %s as %s without a two-column cap",
    (width, budget) => expect(resultColumnBudget(width)).toBe(budget),
  );

  it.each([-1, NaN, Infinity])("safely budgets invalid width %s", (width) => {
    expect(resultColumnBudget(width)).toBe(1);
  });

  it("uses exact additive focus, pin and count-minus-MRU-index scores", () => {
    const mruIds = ["door", "metal", "main"];
    expect(resultColumnScore(columns[1], "door", mruIds, 4)).toBe(100004);
    expect(resultColumnScore(columns[2], "door", mruIds, 4)).toBe(1003);
    expect(resultColumnScore(columns[2], "metal", mruIds, 4)).toBe(101003);
    expect(resultColumnScore(columns[0], "door", mruIds, 4)).toBe(2);
    expect(resultColumnScore(columns[3], "door", mruIds, 4)).toBe(0);
  });

  it("initially ranks eligible columns but renders them in descriptor order", () => {
    const layout = reconcileResultColumnLayout({ columns, focusedId: "door", width: 900 });
    expect(layout.visibleIds).toEqual(["main", "door", "metal"]);
    expect(layout.mruIds).toEqual(["door"]);
    expect(layout.evictedIds).toEqual([]);
  });

  it("allows focus to evict even a pinned column", () => {
    const previous = reconcileResultColumnLayout({ columns, focusedId: "metal", width: 300 });
    const layout = reconcileResultColumnLayout({ columns, focusedId: "wind", width: 300 }, previous);
    expect(layout.visibleIds).toEqual(["wind"]);
    expect(layout.mruIds).toEqual(["wind", "metal"]);
    expect(layout.evictedIds).toEqual([]);
    expect(previous.visibleIds).toEqual(["metal"]);
  });

  it("uses MRU to retain the recently focused unpinned lane on shrink", () => {
    const unpinned = columns.map((column) => ({ ...column, pinned: false }));
    const initial = reconcileResultColumnLayout({ columns: unpinned, focusedId: "wind", width: 1200 });
    const focused = reconcileResultColumnLayout({ columns: unpinned, focusedId: "main", width: 1200 }, initial);
    const shrunk = reconcileResultColumnLayout({ columns: unpinned, focusedId: "main", width: 600 }, focused);
    expect(shrunk.visibleIds).toEqual(["main", "wind"]);
  });

  it("restores width evictions as a stack across incremental growth", () => {
    const initial = reconcileResultColumnLayout({ columns, focusedId: "main", width: 1200 });
    const three = reconcileResultColumnLayout({ columns, focusedId: "main", width: 900 }, initial);
    expect(three.evictedIds).toEqual(["wind"]);
    const two = reconcileResultColumnLayout({ columns, focusedId: "main", width: 600 }, three);
    expect(two.visibleIds).toEqual(["main", "metal"]);
    expect(two.evictedIds).toEqual(["wind", "door"]);
    const restoredThree = reconcileResultColumnLayout({ columns, focusedId: "main", width: 900 }, two);
    expect(restoredThree.visibleIds).toEqual(["main", "door", "metal"]);
    expect(restoredThree.evictedIds).toEqual(["wind"]);
    expect(reconcileResultColumnLayout({ columns, focusedId: "main", width: 1200 }, restoredThree).visibleIds)
      .toEqual(["main", "door", "metal", "wind"]);
  });

  it("does not fill spare slots from arbitrary hidden lanes", () => {
    const initial = reconcileResultColumnLayout({ columns, focusedId: "main", width: 300 });
    const grown = reconcileResultColumnLayout({ columns, focusedId: "main", width: 1200 }, initial);
    expect(grown.visibleIds).toEqual(["main"]);
  });

  it("skips removed and collapsed evictions without mutating descriptors", () => {
    const initial = reconcileResultColumnLayout({ columns, focusedId: "main", width: 1200 });
    const shrunk = reconcileResultColumnLayout({ columns, focusedId: "main", width: 300 }, initial);
    const remaining = Object.freeze(columns.filter((column) => column.id !== "door")
      .map((column) => Object.freeze({ ...column, collapsed: column.id === "wind" })));
    const grown = reconcileResultColumnLayout({ columns: remaining, focusedId: "main", width: 1200 }, shrunk);
    expect(grown.visibleIds).toEqual(["main", "metal"]);
    expect(grown.evictedIds).toEqual([]);
    expect(remaining.find((column) => column.id === "wind")?.collapsed).toBe(true);
  });

  it("keeps focus eligible even when its read-only descriptor is collapsed", () => {
    const collapsed = columns.map((column) => Object.freeze({ ...column, collapsed: true }));
    const layout = reconcileResultColumnLayout({ columns: collapsed, focusedId: "door", width: 1200 });
    expect(layout.visibleIds).toEqual(["door"]);
    expect(collapsed.every((column) => column.collapsed)).toBe(true);
    expect(reconcileResultColumnLayout({ columns: collapsed, focusedId: "missing", width: 1200 }).visibleIds)
      .toEqual(["main"]);
  });

  it("filters manual collapse without generic refill and always retains one eligible lane", () => {
    const initial = reconcileResultColumnLayout({ columns, focusedId: "main", width: 600 });
    const collapsed = columns.map((column) => ({ ...column, collapsed: column.id === "metal" }));
    expect(reconcileResultColumnLayout({ columns: collapsed, focusedId: "main", width: 600 }, initial).visibleIds)
      .toEqual(["main"]);
    expect(reconcileResultColumnLayout({ columns: [columns[1]], focusedId: "missing", width: 600 }, initial).visibleIds)
      .toEqual(["door"]);
  });

  it("keeps reordered visibility in input order and prunes stale MRU IDs", () => {
    const initial = reconcileResultColumnLayout({ columns, focusedId: "wind", width: 1200 });
    const reordered = [columns[2], columns[0], columns[1]];
    const layout = reconcileResultColumnLayout({ columns: reordered, focusedId: "main", width: 1200 }, initial);
    expect(layout.visibleIds).toEqual(["metal", "main", "door"]);
    expect(layout.mruIds).toEqual(["main"]);
    expect(reconcileResultColumnLayout({ columns: [], focusedId: null, width: 900 }, layout).visibleIds).toEqual([]);
  });

  it("starts with relative weight one and ignores invalid stored weights", () => {
    expect(resultColumnWeight({}, "main")).toBe(1);
    for (const weight of [0, -3, NaN, Infinity]) {
      expect(resultColumnWeight({ main: weight }, "main")).toBe(1);
    }
    expect(resultColumnWeight({ main: 2.5 }, "main")).toBe(2.5);
  });

  it("changes only the adjacent pair and preserves its weight sum", () => {
    const weights = Object.freeze({ main: 2, door: 1, metal: 7 });
    const resized = resizeResultColumnPair(weights, "main", "door", 600, 300, -24);
    expect(resized.main).toBeCloseTo(1.92);
    expect(resized.door).toBeCloseTo(1.08);
    expect(resized.main + resized.door).toBe(3);
    expect(resized.metal).toBe(7);
    expect(weights).toEqual({ main: 2, door: 1, metal: 7 });
  });

  it("clamps both sides to 300 pixels without assigning a full layout", () => {
    expect(resizeResultColumnPair({}, "main", "door", 450, 450, 1000)).toEqual({ main: 4 / 3, door: 2 - 4 / 3 });
    expect(resizeResultColumnPair({}, "main", "door", 450, 450, -1000)).toEqual({ main: 2 / 3, door: 2 - 2 / 3 });
    expect(resizeResultColumnPair({}, "main", "door", 300, 300, 24)).toEqual({ main: 1, door: 1 });
  });

  it.each([[299, 300, 24], [0, 0, 24], [NaN, 500, 24], [400, Infinity, 24], [400, 400, NaN], [-1, 800, 24]])(
    "safely ignores tiny or invalid pair geometry %s/%s/%s",
    (leftWidth, rightWidth, delta) => {
      const weights = Object.freeze({ main: 2, door: 1, metal: 7 });
      expect(resizeResultColumnPair(weights, "main", "door", leftWidth, rightWidth, delta)).toBe(weights);
    },
  );

  it("does not resize an ID against itself and equalizes only a real pair", () => {
    const weights = Object.freeze({ main: 3, door: 1, metal: 8 });
    expect(resizeResultColumnPair(weights, "main", "main", 400, 400, 24)).toBe(weights);
    expect(equalizeResultColumnPair(weights, "main", "door")).toEqual({ main: 2, door: 2, metal: 8 });
    expect(equalizeResultColumnPair(weights, "main", "main")).toBe(weights);
  });
});

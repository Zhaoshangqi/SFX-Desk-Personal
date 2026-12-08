import { describe, expect, it, vi } from "vitest";
import { createResultColumns, type ResultColumnHandle } from "./result-columns";

interface TestView {
  draft: string;
  results: { id: string; tags: string[] }[];
  selected: Set<string>;
  scrollTop: number;
  loading: boolean;
  error: string | null;
}

interface TestRuntime {
  controller: AbortController;
}

function blankView(): TestView {
  return { draft: "", results: [], selected: new Set(), scrollTop: 0, loading: false, error: null };
}

function setup(cloneView?: (view: TestView) => TestView) {
  const createView = vi.fn(blankView);
  const createRuntime = vi.fn((): TestRuntime => ({ controller: new AbortController() }));
  const disposeRuntime = vi.fn((runtime: TestRuntime) => runtime.controller.abort());
  const store = createResultColumns<TestView, TestRuntime>({ createView, createRuntime, disposeRuntime, cloneView });
  return { store, createView, createRuntime, disposeRuntime };
}

function handle(column: ResultColumnHandle): ResultColumnHandle {
  return { id: column.id, epoch: column.epoch };
}

describe("result column store", () => {
  it("lets a top tab close the original main without restarting its neighbor", () => {
    const { store } = setup();
    const main = store.focused();
    const other = store.open({ name: "Second", separate: true });
    expect(store.close(main, true)).toBe(true);
    expect(store.focused()).toBe(other);
    expect(other.runtime.controller.signal.aborted).toBe(false);
    expect(main.runtime.controller.signal.aborted).toBe(true);
    expect(store.close(other, true)).toBe(true);
    expect(store.focused()).toMatchObject({ id: "main", view: blankView() });
  });

  it("starts with one factory-owned main column and a stable enabled snapshot", () => {
    const current = setup();
    const snapshot = current.store.getSnapshot();
    const main = current.store.focused();

    expect(snapshot).toEqual({ columns: [main], focusedId: "main", enabled: true });
    expect(main).toEqual({
      id: "main", epoch: expect.any(Object), name: "搜索结果", renamed: false,
      pinned: false, collapsed: false, kind: "search", view: blankView(), runtime: expect.any(Object),
    });
    expect(current.store.get(handle(main))).toBe(main);
    expect(current.store.getSnapshot()).toBe(snapshot);
    expect(current.createView).toHaveBeenCalledTimes(1);
    expect(current.createRuntime).toHaveBeenCalledTimes(1);
    expect(current.disposeRuntime).not.toHaveBeenCalled();
  });

  it("publishes stable snapshots only for actual changes and supports unsubscribe", () => {
    const { store } = setup();
    const main = store.focused();
    const initial = store.getSnapshot();
    const observed: ReturnType<typeof store.getSnapshot>[] = [];
    const listener = vi.fn(() => observed.push(store.getSnapshot()));
    const unsubscribe = store.subscribe(listener);

    expect(listener).not.toHaveBeenCalled();
    expect(store.focus(main)).toBe(true);
    store.setEnabled(true);
    store.setView(main, (view) => view);
    store.configure(main, {});
    store.configure(main, { name: main.name, pinned: false, collapsed: false });
    store.configure(main, { name: undefined, pinned: undefined, collapsed: undefined });
    expect(store.getSnapshot()).toBe(initial);
    expect(listener).not.toHaveBeenCalled();

    store.setEnabled(false);
    const disabled = store.getSnapshot();
    expect(disabled).not.toBe(initial);
    expect(disabled.columns).toBe(initial.columns);
    expect(initial.enabled).toBe(true);
    expect(observed).toEqual([disabled]);
    store.setEnabled(false);
    expect(store.getSnapshot()).toBe(disabled);
    expect(listener).toHaveBeenCalledTimes(1);

    unsubscribe();
    unsubscribe();
    store.configure(main, { name: "Renamed" });
    expect(listener).toHaveBeenCalledTimes(1);
  });

  it("configures metadata immutably without replacing the view, runtime, or epoch", () => {
    const current = setup();
    const { store } = current;
    const main = store.focused();
    store.open({ name: "Other" });
    const initial = store.getSnapshot();
    const listener = vi.fn();
    store.subscribe(listener);
    store.configure(main, { name: "Custom", pinned: true, collapsed: true });
    const configured = store.get(handle(main))!;

    expect(configured).toEqual({ ...main, name: "Custom", renamed: true, pinned: true, collapsed: true });
    expect(configured).not.toBe(main);
    expect(configured.view).toBe(main.view);
    expect(configured.runtime).toBe(main.runtime);
    expect(configured.epoch).toBe(main.epoch);
    expect(initial.columns[0]).toBe(main);
    expect(main.name).toBe("搜索结果");
    expect(listener).toHaveBeenCalledTimes(1);
    expect(current.createRuntime).toHaveBeenCalledTimes(2);
    expect(current.disposeRuntime).not.toHaveBeenCalled();

    store.configure(main, { pinned: false, collapsed: false });
    expect(store.get(main)).toMatchObject({ name: "Custom", renamed: true, pinned: false, collapsed: false });
    store.configure(main, { name: "" });
    expect(store.get(main)).toMatchObject({ name: "", renamed: true });
  });

  it("discards other lanes including pinned ones while retaining focused main on disable", () => {
    const current = setup();
    const { store } = current;
    const main = store.focused();
    const first = store.open({ name: "First" });
    const second = store.open({ name: "Second" });
    store.configure(first, { pinned: true, collapsed: true });
    store.configure(second, { pinned: true });
    store.configure(main, { name: "Keep main", pinned: true });
    store.focus(main);
    const kept = store.focused();
    const before = store.getSnapshot();

    store.setEnabled(false);
    expect(store.getSnapshot()).toEqual({ columns: [kept], focusedId: "main", enabled: false });
    expect(store.get(main)).toBe(kept);
    expect(kept.runtime).toBe(main.runtime);
    expect(kept.epoch).toBe(main.epoch);
    expect(store.get(first)).toBeUndefined();
    expect(store.get(second)).toBeUndefined();
    expect(before.columns).toHaveLength(3);
    expect(current.disposeRuntime.mock.calls).toEqual([[first.runtime], [second.runtime]]);
    const disabled = store.getSnapshot();
    store.setEnabled(false);
    expect(store.getSnapshot()).toBe(disabled);
    store.setEnabled(true);
    expect(store.getSnapshot().columns).toBe(disabled.columns);
    expect(store.getSnapshot().columns).toEqual([kept]);
    expect(current.createRuntime).toHaveBeenCalledTimes(3);
  });

  it("appends independent UUID columns for duplicate explicit opens", () => {
    const current = setup();
    const { store } = current;
    store.setEnabled(true);
    const main = store.focused();
    const first = store.open({ name: "Same node" });
    const second = store.open({ name: "Same node" });

    expect(store.getSnapshot().columns).toEqual([main, first, second]);
    expect(first.id).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i);
    expect(second.id).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i);
    expect(new Set([main.id, first.id, second.id]).size).toBe(3);
    expect(new Set([main.epoch, first.epoch, second.epoch]).size).toBe(3);
    expect(first.view).not.toBe(second.view);
    expect(first.runtime).not.toBe(second.runtime);
    expect(first.runtime.controller.signal.aborted).toBe(false);
    expect(store.focused()).toBe(second);
    expect(first).toMatchObject({ kind: "search", renamed: false, pinned: false, collapsed: false });
    expect(current.createView).toHaveBeenCalledTimes(3);
    expect(current.createRuntime).toHaveBeenCalledTimes(3);
    expect(current.disposeRuntime).not.toHaveBeenCalled();
  });

  it("does not reuse an empty origin seed", () => {
    const { store } = setup();
    store.setEnabled(true);
    const first = store.open({ name: "Empty", kind: "audio", originSeed: "" });
    const second = store.open({ name: "Empty", kind: "audio", originSeed: "" });
    expect(second.id).not.toBe(first.id);
    expect(store.getSnapshot().columns).toHaveLength(3);
  });

  it("clones each supplied view to isolate nested results, selection, and the source", () => {
    const cloneView = vi.fn((view: TestView): TestView => ({
      ...view, results: view.results.map((result) => ({ ...result, tags: [...result.tags] })), selected: new Set(view.selected),
    }));
    const current = setup(cloneView);
    const { store } = current;
    const source = { ...blankView(), draft: "metal", results: [{ id: "hit", tags: ["door"] }], selected: new Set(["hit"]) };
    store.setEnabled(true);
    const first = store.open({ name: "Copy", view: source });
    const second = store.open({ name: "Copy", view: source });

    expect(first.view).toEqual(source);
    expect(second.view).toEqual(source);
    expect(first.view).not.toBe(source);
    expect(first.view.results[0]).not.toBe(second.view.results[0]);
    first.view.results[0].tags.push("changed");
    first.view.selected.add("another");
    first.view.draft = "changed";
    expect(source.results[0].tags).toEqual(["door"]);
    expect(second.view.results[0].tags).toEqual(["door"]);
    expect(source.selected).toEqual(new Set(["hit"]));
    expect(second.view.selected).toEqual(new Set(["hit"]));
    expect(second.view.draft).toBe("metal");
    expect(cloneView).toHaveBeenCalledTimes(2);
    expect(current.createView).toHaveBeenCalledTimes(1);
  });

  it.each([0, false, "", null])("accepts the supplied falsy generic view %j", (view) => {
    const createView = vi.fn((): unknown => "factory");
    const cloneView = vi.fn((supplied: unknown) => supplied);
    const store = createResultColumns<unknown, object>({ createView, createRuntime: () => ({}), disposeRuntime: () => {}, cloneView });
    const opened = store.open({ name: "Falsy", view });
    expect(opened.view).toBe(view);
    expect(cloneView).toHaveBeenCalledExactlyOnceWith(view);
    expect(createView).toHaveBeenCalledTimes(1);
  });

  it("uses supplied views directly when no cloning policy is provided", () => {
    const current = setup();
    const supplied = blankView();
    const opened = current.store.open({ name: "Supplied", view: supplied });
    expect(opened.view).toBe(supplied);
    expect(current.createView).toHaveBeenCalledTimes(1);
  });

  it("preserves main metadata while a disabled open replaces its view, runtime, and seed even when pinned", () => {
    const current = setup();
    const { store } = current;
    const target = store.open({ name: "Old", kind: "audio", originSeed: "old" });
    store.configure(target, { name: "Custom", pinned: true });
    store.setEnabled(false);
    const before = store.getSnapshot();
    const main = store.focused();
    const priorDisposals = current.disposeRuntime.mock.calls.length;
    const supplied = { ...blankView(), draft: "new" };
    const opened = store.open({ name: "New", kind: "similar", originSeed: "new", view: supplied });

    expect(opened).toMatchObject({ id: "main", name: "Custom", renamed: true, kind: "audio", originSeed: "new", pinned: true, collapsed: false });
    expect(opened.view).toBe(supplied);
    expect(opened.epoch).not.toBe(main.epoch);
    expect(opened.runtime).not.toBe(main.runtime);
    expect(store.get(main)).toBeUndefined();
    expect(store.getSnapshot().columns).toEqual([opened]);
    expect(before.columns[0]).toMatchObject({ name: "Custom", kind: "audio", originSeed: "old" });
    expect(store.focused()).toBe(opened);
    expect(current.disposeRuntime).toHaveBeenCalledTimes(priorDisposals + 1);
    expect(current.disposeRuntime).toHaveBeenLastCalledWith(main.runtime);
  });

  it("clears an absent seed but preserves kind and name on disabled replacement", () => {
    const cloneView = vi.fn((view: TestView) => ({ ...view }));
    const current = setup(cloneView);
    const { store } = current;
    const first = store.open({ name: "Audio", kind: "audio", originSeed: "seed", view: { ...blankView(), draft: "old" } });
    store.setEnabled(false);
    const replacement = store.open({ name: "Search" });
    expect(replacement).toMatchObject({ id: "main", kind: "audio", name: "Audio", renamed: false });
    expect(replacement.originSeed).toBeUndefined();
    expect(replacement.view).toEqual(blankView());
    expect(replacement.view).not.toBe(first.view);
    expect(replacement.epoch).not.toBe(first.epoch);
    expect(current.createView).toHaveBeenCalledTimes(2);
    expect(cloneView).toHaveBeenCalledTimes(2);
  });

  it("reuses only an unpinned matching truthy seed and kind with a new lifetime", () => {
    const current = setup();
    const { store } = current;
    store.setEnabled(true);
    const first = store.open({ name: "First", kind: "audio", originSeed: "seed" });
    const differentKind = store.open({ name: "Different kind", kind: "similar", originSeed: "seed" });
    const differentSeed = store.open({ name: "Different seed", kind: "audio", originSeed: "other" });
    const replacement = store.open({ name: "Replacement", kind: "audio", originSeed: "seed" });

    expect(replacement.id).toBe(first.id);
    expect(replacement.epoch).not.toBe(first.epoch);
    expect(replacement.runtime).not.toBe(first.runtime);
    expect(replacement.view).not.toBe(first.view);
    expect(store.get(first)).toBeUndefined();
    expect(store.getSnapshot().columns.slice(1)).toEqual([replacement, differentKind, differentSeed]);
    expect(store.focused()).toBe(replacement);
    expect(current.disposeRuntime).toHaveBeenCalledExactlyOnceWith(first.runtime);
  });

  it("can reuse main by seed after enabling multicolumn mode", () => {
    const { store } = setup();
    store.setEnabled(false);
    const original = store.open({ name: "Main seed", originSeed: "seed" });
    store.setEnabled(true);
    const other = store.open({ name: "Other" });
    const replacement = store.open({ name: "New main", originSeed: "seed" });
    expect(replacement.id).toBe("main");
    expect(replacement.epoch).not.toBe(original.epoch);
    expect(store.getSnapshot().columns).toEqual([replacement, other]);
    expect(store.focused()).toBe(replacement);
  });

  it("skips pinned seed matches and reuses the first remaining unpinned match", () => {
    const current = setup();
    const { store } = current;
    store.setEnabled(true);
    const first = store.open({ name: "Pinned", kind: "audio", originSeed: "seed" });
    store.configure(first, { pinned: true });
    const second = store.open({ name: "New", kind: "audio", originSeed: "seed" });
    const replacement = store.open({ name: "Reuse", kind: "audio", originSeed: "seed" });
    expect(second.id).not.toBe(first.id);
    expect(replacement.id).toBe(second.id);
    expect(store.get(first)).toMatchObject({ name: "Pinned", pinned: true });
    expect(current.disposeRuntime).toHaveBeenCalledExactlyOnceWith(second.runtime);

    store.configure(first, { pinned: false });
    const earliest = store.open({ name: "Earliest", kind: "audio", originSeed: "seed" });
    expect(earliest.id).toBe(first.id);
    expect(store.get(replacement)).toBe(replacement);
  });

  it("focuses by both id and epoch without replacing or disposing runtimes", () => {
    const current = setup();
    const { store } = current;
    store.setEnabled(true);
    const first = store.open({ name: "First" });
    const second = store.open({ name: "Second" });
    const before = store.getSnapshot();
    const listener = vi.fn();
    store.subscribe(listener);

    expect(store.get({ id: first.id, epoch: {} })).toBeUndefined();
    expect(store.get({ id: "missing", epoch: first.epoch })).toBeUndefined();
    expect(store.focus({ id: first.id, epoch: {} })).toBe(false);
    expect(store.focus({ id: "missing", epoch: first.epoch })).toBe(false);
    expect(store.getSnapshot()).toBe(before);
    expect(store.focus(handle(first))).toBe(true);
    expect(store.focused()).toBe(first);
    expect(store.getSnapshot().columns).toBe(before.columns);
    expect(before.focusedId).toBe(second.id);
    expect(listener).toHaveBeenCalledTimes(1);
    expect(current.createRuntime).toHaveBeenCalledTimes(3);
    expect(current.disposeRuntime).not.toHaveBeenCalled();
    expect(second.runtime.controller.signal.aborted).toBe(false);
  });

  it("keeps background view updates in their originating column without stealing focus", async () => {
    const { store } = setup();
    store.setEnabled(true);
    const first = store.open({ name: "First" });
    const second = store.open({ name: "Second" });
    const before = store.getSnapshot();
    await Promise.resolve().then(() => store.setView(handle(first), (view) => ({
      ...view, draft: "background", results: [{ id: "hit", tags: [] }], selected: new Set(["hit"]), scrollTop: 240, loading: true, error: "owned",
    })));

    const updated = store.get(first)!;
    expect(updated.view).toMatchObject({ draft: "background", results: [{ id: "hit", tags: [] }], scrollTop: 240, loading: true, error: "owned" });
    expect(updated.view.selected).toEqual(new Set(["hit"]));
    expect(updated.runtime).toBe(first.runtime);
    expect(updated.epoch).toBe(first.epoch);
    expect(store.get(second)).toBe(second);
    expect(second.view).toEqual(blankView());
    expect(first.view).toEqual(blankView());
    expect(store.focused()).toBe(second);
    expect(before.columns[1]).toBe(first);
  });

  it.each([true, false])("closes only a nonmain runtime when focused=%s", (focused) => {
    const current = setup();
    const { store } = current;
    const main = store.focused();
    store.setEnabled(true);
    const target = store.open({ name: "Target" });
    const other = store.open({ name: "Other" });
    if (focused) store.focus(target);
    const before = store.getSnapshot();
    const listener = vi.fn();
    store.subscribe(listener);

    expect(store.close(handle(target))).toBe(true);
    expect(store.get(target)).toBeUndefined();
    expect(store.getSnapshot().columns).toEqual([main, other]);
    expect(store.focused()).toBe(focused ? main : other);
    expect(before.columns).toEqual([main, target, other]);
    expect(current.disposeRuntime).toHaveBeenCalledExactlyOnceWith(target.runtime);
    expect(current.createRuntime).toHaveBeenCalledTimes(3);
    expect(listener).toHaveBeenCalledTimes(1);
    const after = store.getSnapshot();
    expect(store.close(target)).toBe(false);
    expect(store.getSnapshot()).toBe(after);
    expect(current.disposeRuntime).toHaveBeenCalledTimes(1);
  });

  it("refuses pinned or invalid close targets without notification or disposal", () => {
    const current = setup();
    const { store } = current;
    const main = store.focused();
    store.setEnabled(true);
    const other = store.open({ name: "Pinned" });
    store.configure(main, { pinned: true });
    store.configure(other, { pinned: true });
    const before = store.getSnapshot();
    const listener = vi.fn();
    store.subscribe(listener);

    expect(store.close(main)).toBe(false);
    expect(store.close(other)).toBe(false);
    expect(store.close({ id: other.id, epoch: {} })).toBe(false);
    expect(store.close({ id: "missing", epoch: main.epoch })).toBe(false);
    expect(store.getSnapshot()).toBe(before);
    expect(listener).not.toHaveBeenCalled();
    expect(current.disposeRuntime).not.toHaveBeenCalled();
  });

  it.each(["main", "donor", "other"])("rehomes the first donor, including its pin, while focus belongs to %s", (focused) => {
    const cloneView = vi.fn((view: TestView) => ({ ...view }));
    const current = setup(cloneView);
    const { store } = current;
    const main = store.focused();
    store.setEnabled(true);
    const donor = store.open({ name: "Donor", kind: "audio", originSeed: "donor-seed", view: { ...blankView(), draft: "donor", scrollTop: 80 } });
    store.configure(donor, { name: "Renamed donor", pinned: true, collapsed: true });
    const other = store.open({ name: "Other" });
    store.focus(focused === "donor" ? donor : focused === "main" ? main : other);
    const transferred = store.get(donor)!;
    const before = store.getSnapshot();
    const listener = vi.fn();
    store.subscribe(listener);

    expect(store.close(handle(main))).toBe(true);
    const rehomed = store.getSnapshot().columns[0];
    expect(rehomed).toEqual({ ...transferred, id: "main", epoch: rehomed.epoch, runtime: rehomed.runtime });
    expect(rehomed.epoch).not.toBe(main.epoch);
    expect(rehomed.epoch).not.toBe(donor.epoch);
    expect(rehomed.runtime).not.toBe(main.runtime);
    expect(rehomed.runtime).not.toBe(donor.runtime);
    expect(rehomed.view).toEqual(donor.view);
    expect(rehomed.view).not.toBe(donor.view);
    expect(store.get(main)).toBeUndefined();
    expect(store.get(donor)).toBeUndefined();
    expect(store.getSnapshot().columns).toEqual([rehomed, other]);
    expect(store.focused()).toBe(focused === "donor" ? rehomed : other);
    expect(before.columns).toEqual([main, transferred, other]);
    expect(current.disposeRuntime.mock.calls).toEqual([[main.runtime], [donor.runtime]]);
    expect(current.createRuntime).toHaveBeenCalledTimes(4);
    expect(current.createView).toHaveBeenCalledTimes(2);
    expect(cloneView).toHaveBeenCalledTimes(2);
    expect(cloneView).toHaveBeenLastCalledWith(donor.view);
    expect(listener).toHaveBeenCalledTimes(1);
    expect(store.close(rehomed)).toBe(false);
  });

  it.each([true, false])("resets the last main with factories while preserving enabled=%s", (enabled) => {
    const current = setup();
    const { store } = current;
    store.setEnabled(false);
    const populated = store.open({ name: "Populated", kind: "audio", originSeed: "seed", view: { ...blankView(), draft: "old" } });
    store.configure(populated, { name: "Custom", collapsed: true });
    store.setEnabled(enabled);
    expect(store.close(populated)).toBe(true);
    const reset = store.focused();

    expect(reset).toEqual({ id: "main", epoch: expect.any(Object), name: "搜索结果", renamed: false, pinned: false, collapsed: false, kind: "search", view: blankView(), runtime: expect.any(Object) });
    expect(reset.originSeed).toBeUndefined();
    expect(reset.view).not.toBe(populated.view);
    expect(reset.runtime).not.toBe(populated.runtime);
    expect(reset.epoch).not.toBe(populated.epoch);
    expect(store.get(populated)).toBeUndefined();
    expect(store.getSnapshot()).toEqual({ columns: [reset], focusedId: "main", enabled });
    expect(current.createView).toHaveBeenCalledTimes(2);
    expect(current.createRuntime).toHaveBeenCalledTimes(3);
    expect(store.close(reset)).toBe(true);
    expect(store.get(reset)).toBeUndefined();
    expect(current.createView).toHaveBeenCalledTimes(3);
    expect(current.disposeRuntime).toHaveBeenCalledTimes(3);
  });

  it.each(["replace", "reuse", "close", "rehome-main", "rehome-donor", "reset", "dispose"])("rejects late updates after %s", async (retirement) => {
    const current = setup();
    const { store } = current;
    if (retirement === "replace") store.setEnabled(false);
    let target = store.focused();
    if (["reuse", "close", "rehome-donor"].includes(retirement)) {
      store.setEnabled(true);
      target = store.open({ name: "Target", originSeed: "seed" });
    }
    if (retirement === "rehome-main") {
      store.setEnabled(true);
      store.open({ name: "Donor" });
    }
    const retired = handle(target);
    const update = vi.fn((view: TestView) => ({ ...view, draft: "late" }));
    const completion = Promise.resolve().then(() => store.setView(retired, update));
    if (retirement === "replace" || retirement === "reuse") store.open({ name: "Replacement", originSeed: "seed" });
    else if (retirement === "rehome-donor") store.close(store.getSnapshot().columns[0]);
    else if (retirement === "dispose") store.dispose();
    else store.close(retired);
    const after = store.getSnapshot();
    const listener = vi.fn();
    store.subscribe(listener);
    const disposalCount = current.disposeRuntime.mock.calls.length;

    await completion;
    store.setView(retired, update);
    store.configure(retired, { name: "Late", pinned: true, collapsed: true });
    expect(store.focus(retired)).toBe(false);
    expect(store.close(retired)).toBe(false);
    expect(store.get(retired)).toBeUndefined();
    expect(store.getSnapshot()).toBe(after);
    expect(update).not.toHaveBeenCalled();
    expect(listener).not.toHaveBeenCalled();
    expect(current.disposeRuntime).toHaveBeenCalledTimes(disposalCount);
  });

  it("invalidates retired handles before runtime cleanup callbacks can update them", () => {
    const current = setup();
    const { store } = current;
    const main = store.focused();
    store.setEnabled(true);
    const donor = store.open({ name: "Donor" });
    const update = vi.fn((view: TestView) => ({ ...view, draft: "cleanup" }));
    current.disposeRuntime.mockImplementation((runtime) => {
      expect(store.get(main)).toBeUndefined();
      expect(store.get(donor)).toBeUndefined();
      store.setView(main, update);
      store.setView(donor, update);
      runtime.controller.abort();
    });

    expect(store.close(main)).toBe(true);
    expect(update).not.toHaveBeenCalled();
    expect(store.focused().view).toBe(donor.view);
    expect(current.disposeRuntime).toHaveBeenCalledTimes(2);
  });

  it("does not publish an updater result if its handle is retired during the callback", () => {
    const { store } = setup();
    store.setEnabled(false);
    const main = store.focused();
    store.setView(main, (view) => {
      store.open({ name: "Replacement", view: { ...blankView(), draft: "replacement" } });
      return { ...view, draft: "obsolete callback" };
    });
    expect(store.get(main)).toBeUndefined();
    expect(store.focused().view.draft).toBe("replacement");
  });

  it("disposes every lifetime exactly once and ignores all late setters", () => {
    const current = setup();
    const { store } = current;
    store.setEnabled(false);
    const originalMain = store.focused();
    const replacedMain = store.open({ name: "Main seed", originSeed: "main" });
    store.setEnabled(true);
    const first = store.open({ name: "Seed", originSeed: "seed" });
    const reused = store.open({ name: "Reuse", originSeed: "seed" });
    const closed = store.open({ name: "Closed" });
    store.close(closed);
    store.close(replacedMain);
    const rehomed = store.getSnapshot().columns[0];
    const other = store.open({ name: "Other" });
    store.configure(other, { pinned: true });
    const unsubscribe = store.subscribe(vi.fn());
    store.dispose();
    const terminal = store.getSnapshot();
    const update = vi.fn((view: TestView) => ({ ...view, draft: "late" }));
    const lateListener = vi.fn();
    const unsubscribeLate = store.subscribe(lateListener);

    for (const column of [originalMain, replacedMain, first, reused, closed, rehomed, other]) {
      expect(store.get(column)).toBeUndefined();
      expect(store.focus(column)).toBe(false);
      expect(store.close(column)).toBe(false);
      store.setView(column, update);
      store.configure(column, { name: "Late", pinned: false });
    }
    store.setEnabled(false);
    store.dispose();
    unsubscribe();
    unsubscribeLate();
    expect(store.getSnapshot()).toBe(terminal);
    expect(update).not.toHaveBeenCalled();
    expect(lateListener).not.toHaveBeenCalled();
    const created = current.createRuntime.mock.results.map((result) => result.value);
    const disposed = current.disposeRuntime.mock.calls.map(([runtime]) => runtime);
    expect(disposed).toHaveLength(created.length);
    expect(new Set(disposed)).toEqual(new Set(created));
    for (const runtime of created) expect(runtime.controller.signal.aborted).toBe(true);
  });

  it("does not allocate or reopen a disposed store", () => {
    const current = setup();
    current.store.dispose();
    const terminal = current.store.getSnapshot();
    expect(() => current.store.open({ name: "Late open" })).toThrow(/disposed/i);
    expect(current.store.getSnapshot()).toBe(terminal);
    expect(current.createView).toHaveBeenCalledTimes(1);
    expect(current.createRuntime).toHaveBeenCalledTimes(1);
    expect(current.disposeRuntime).toHaveBeenCalledTimes(1);
  });

  it("clones supplied replacement views for both disabled opens and seeded reuse", () => {
    const cloneView = vi.fn((view: TestView) => ({ ...view, selected: new Set(view.selected) }));
    const current = setup(cloneView);
    const { store } = current;
    store.setEnabled(false);
    const supplied = blankView();
    const first = store.open({ name: "Disabled", originSeed: "seed", view: supplied });
    store.setEnabled(true);
    const replacement = store.open({ name: "Reuse", originSeed: "seed", view: supplied });
    expect(first.view).not.toBe(supplied);
    expect(replacement.view).not.toBe(supplied);
    expect(replacement.view.selected).not.toBe(first.view.selected);
    expect(cloneView).toHaveBeenCalledTimes(2);
    expect(current.createView).toHaveBeenCalledTimes(1);
  });

  it("still attempts each runtime disposal once if a cleanup throws", () => {
    const current = setup();
    const { store } = current;
    store.setEnabled(true);
    store.open({ name: "Other" });
    const owned = store.getSnapshot().columns;
    const failure = new Error("cleanup failed");
    current.disposeRuntime.mockImplementation((runtime) => {
      runtime.controller.abort();
      if (runtime === owned[0].runtime) throw failure;
    });

    expect(() => store.dispose()).toThrow();
    expect(current.disposeRuntime.mock.calls).toEqual(owned.map((column) => [column.runtime]));
    for (const column of owned) expect(store.get(column)).toBeUndefined();
    expect(() => store.dispose()).not.toThrow();
    expect(current.disposeRuntime).toHaveBeenCalledTimes(2);
  });

  it("cleans up the donor and publishes rehome even if old main cleanup throws", () => {
    const current = setup();
    const { store } = current;
    const main = store.focused();
    store.setEnabled(true);
    const donor = store.open({ name: "Donor" });
    const observed: ReturnType<typeof store.getSnapshot>[] = [];
    store.subscribe(() => observed.push(store.getSnapshot()));
    current.disposeRuntime.mockImplementation((runtime) => {
      runtime.controller.abort();
      if (runtime === main.runtime) throw new Error("main cleanup failed");
    });

    expect(() => store.close(main)).toThrow();
    expect(current.disposeRuntime.mock.calls).toEqual([[main.runtime], [donor.runtime]]);
    expect(store.get(main)).toBeUndefined();
    expect(store.get(donor)).toBeUndefined();
    expect(store.focused()).toMatchObject({ id: "main", name: "Donor" });
    expect(observed).toEqual([store.getSnapshot()]);
    expect(store.close(main)).toBe(false);
    store.dispose();
    expect(current.disposeRuntime).toHaveBeenCalledTimes(3);
  });

  it("rehomes focused nonmain content on disable and disposes every previous runtime including pinned others", () => {
    const cloneView = vi.fn((view: TestView) => ({ ...view }));
    const current = setup(cloneView);
    const { store } = current;
    const main = store.focused();
    store.configure(main, { pinned: true });
    const other = store.open({ name: "Pinned other" });
    store.configure(other, { pinned: true, collapsed: true });
    const kept = store.open({ name: "Keep", kind: "audio", originSeed: "seed", view: { ...blankView(), draft: "keep", scrollTop: 123 } });
    store.configure(kept, { name: "Custom keep", pinned: true });
    const configured = store.get(kept)!;
    const before = store.getSnapshot();
    const listener = vi.fn();
    store.subscribe(listener);

    store.setEnabled(false);
    const rehomed = store.focused();
    expect(rehomed).toEqual({ ...configured, id: "main", epoch: rehomed.epoch, runtime: rehomed.runtime });
    expect(rehomed.view).toEqual(kept.view);
    expect(rehomed.view).not.toBe(kept.view);
    expect(rehomed.epoch).not.toBe(main.epoch);
    expect(rehomed.epoch).not.toBe(kept.epoch);
    expect(rehomed.runtime).not.toBe(kept.runtime);
    expect(store.getSnapshot()).toEqual({ columns: [rehomed], focusedId: "main", enabled: false });
    for (const column of before.columns) expect(store.get(column)).toBeUndefined();
    expect(current.disposeRuntime.mock.calls).toEqual(before.columns.map((column) => [column.runtime]));
    expect(current.createRuntime).toHaveBeenCalledTimes(4);
    expect(current.createView).toHaveBeenCalledTimes(2);
    expect(cloneView).toHaveBeenCalledTimes(2);
    expect(cloneView).toHaveBeenLastCalledWith(kept.view);
    expect(listener).toHaveBeenCalledTimes(1);
    const disabled = store.getSnapshot();
    store.setEnabled(true);
    expect(store.getSnapshot().columns).toBe(disabled.columns);
    expect(store.focused()).toBe(rehomed);
    expect(current.createRuntime).toHaveBeenCalledTimes(4);
    expect(current.disposeRuntime).toHaveBeenCalledTimes(3);
  });

  it("refuses collapse of the last uncollapsed lane without blocking other metadata changes", () => {
    const { store } = setup();
    const main = store.focused();
    const before = store.getSnapshot();
    const listener = vi.fn();
    store.subscribe(listener);
    store.configure(main, { collapsed: true });
    expect(store.getSnapshot()).toBe(before);
    expect(store.focused()).toBe(main);
    expect(listener).not.toHaveBeenCalled();
    store.configure(main, { name: "Custom", pinned: true, collapsed: true });
    expect(store.focused()).toMatchObject({ id: "main", name: "Custom", renamed: true, pinned: true, collapsed: false });
    expect(listener).toHaveBeenCalledTimes(1);
  });

  it("collapsing focus chooses the first uncollapsed survivor while retaining all views and runtimes", () => {
    const current = setup();
    const { store } = current;
    const main = store.focused();
    const first = store.open({ name: "First" });
    const second = store.open({ name: "Second" });
    store.configure(main, { collapsed: true });
    store.configure(second, { pinned: true });
    const listener = vi.fn();
    store.subscribe(listener);
    store.configure(second, { collapsed: true });
    expect(store.focused()).toBe(first);
    expect(store.get(second)).toMatchObject({ collapsed: true, pinned: true });
    expect(store.get(second)!.view).toBe(second.view);
    expect(store.get(second)!.runtime).toBe(second.runtime);
    expect(store.get(second)!.epoch).toBe(second.epoch);
    expect(store.getSnapshot().columns).toHaveLength(3);
    expect(listener).toHaveBeenCalledTimes(1);
    expect(current.disposeRuntime).not.toHaveBeenCalled();
    const before = store.getSnapshot();
    store.configure(first, { collapsed: true });
    expect(store.getSnapshot()).toBe(before);
    expect(listener).toHaveBeenCalledTimes(1);
  });

  it("focusing a collapsed lane uncollapses it in a single publication without replacing its lifetime", () => {
    const current = setup();
    const { store } = current;
    const main = store.focused();
    const other = store.open({ name: "Other" });
    store.configure(main, { collapsed: true });
    const before = store.getSnapshot();
    const listener = vi.fn();
    store.subscribe(listener);

    expect(store.focus(handle(main))).toBe(true);
    expect(store.focused()).toMatchObject({ id: "main", collapsed: false });
    expect(store.focused().view).toBe(main.view);
    expect(store.focused().runtime).toBe(main.runtime);
    expect(store.focused().epoch).toBe(main.epoch);
    expect(store.get(other)).toBe(other);
    expect(before.columns[0].collapsed).toBe(true);
    expect(listener).toHaveBeenCalledTimes(1);
    expect(current.disposeRuntime).not.toHaveBeenCalled();
    expect(current.createRuntime).toHaveBeenCalledTimes(2);
  });

  it("expanding a collapsed lane through configuration also focuses it", () => {
    const { store } = setup();
    const main = store.focused();
    store.open({ name: "Other" });
    store.configure(main, { collapsed: true });
    const listener = vi.fn();
    store.subscribe(listener);
    store.configure(main, { collapsed: false });
    expect(store.focused()).toMatchObject({ id: "main", collapsed: false });
    expect(listener).toHaveBeenCalledTimes(1);
  });

  it("closing focus skips collapsed main in favor of the first uncollapsed survivor", () => {
    const { store } = setup();
    const main = store.focused();
    const first = store.open({ name: "First" });
    const target = store.open({ name: "Target" });
    store.configure(main, { collapsed: true });
    expect(store.close(target)).toBe(true);
    expect(store.focused()).toBe(first);
    expect(store.get(main)).toMatchObject({ collapsed: true });
  });

  it("closing the only uncollapsed lane falls back to and expands the first survivor", () => {
    const { store } = setup();
    const main = store.focused();
    const other = store.open({ name: "Collapsed other" });
    const target = store.open({ name: "Target" });
    store.configure(main, { collapsed: true });
    store.configure(other, { collapsed: true });
    expect(store.close(target)).toBe(true);
    expect(store.focused()).toMatchObject({ id: "main", collapsed: false });
    expect(store.focused().runtime).toBe(main.runtime);
    expect(store.focused().epoch).toBe(main.epoch);
    expect(store.get(other)).toMatchObject({ collapsed: true });
  });

  it("enabled seeded reuse expands its target and retains the prior rename flag", () => {
    const current = setup();
    const { store } = current;
    const target = store.open({ name: "Seed", kind: "audio", originSeed: "seed" });
    store.configure(target, { name: "Custom", collapsed: true });
    expect(store.focused().id).toBe("main");
    const replacement = store.open({ name: "Updated", kind: "audio", originSeed: "seed" });
    expect(replacement).toMatchObject({ id: target.id, name: "Updated", renamed: true, collapsed: false });
    expect(store.focused()).toBe(replacement);
    expect(store.get(target)).toBeUndefined();
    expect(current.disposeRuntime).toHaveBeenCalledExactlyOnceWith(target.runtime);
  });

  it.each([
    { source: "second", target: "first", before: true, order: ["main", "second", "first", "third"] },
    { source: "first", target: "second", before: false, order: ["main", "second", "first", "third"] },
    { source: "main", target: "third", before: false, order: ["first", "second", "third", "main"] },
    { source: "third", target: "main", before: true, order: ["third", "main", "first", "second"] },
    { source: "main", target: "second", before: true, order: ["first", "main", "second", "third"] },
    { source: "third", target: "first", before: false, order: ["main", "first", "third", "second"] },
  ])("reorders $source relative to $target with before=$before without replacing any column", ({ source, target, before, order }) => {
    const current = setup();
    const { store } = current;
    const main = store.focused();
    const first = store.open({ name: "First" });
    const second = store.open({ name: "Second" });
    const third = store.open({ name: "Third" });
    store.configure(first, { pinned: true, collapsed: true });
    const original = store.getSnapshot();
    const columns: Record<string, typeof main> = { main, first: store.get(first)!, second, third };
    const listener = vi.fn();
    store.subscribe(listener);

    store.reorder(columns[source].id, columns[target].id, before);
    expect(store.getSnapshot().columns).toEqual(order.map((name) => columns[name]));
    expect(store.getSnapshot().columns).not.toBe(original.columns);
    expect(original.columns).toEqual([columns.main, columns.first, columns.second, columns.third]);
    for (const column of original.columns) {
      expect(store.get(column)).toBe(column);
      expect(store.getSnapshot().columns.find((entry) => entry.id === column.id)).toBe(column);
    }
    expect(store.getSnapshot().focusedId).toBe(original.focusedId);
    expect(store.focused()).toBe(third);
    expect(store.get(first)).toMatchObject({ pinned: true, collapsed: true });
    expect(listener).toHaveBeenCalledTimes(1);
    expect(current.createView).toHaveBeenCalledTimes(4);
    expect(current.createRuntime).toHaveBeenCalledTimes(4);
    expect(current.disposeRuntime).not.toHaveBeenCalled();
  });

  it("does not publish invalid, identical, or already-satisfied reorder requests", () => {
    const current = setup();
    const { store } = current;
    const main = store.focused();
    const other = store.open({ name: "Other" });
    const before = store.getSnapshot();
    const listener = vi.fn();
    store.subscribe(listener);
    store.reorder("missing", other.id, true);
    store.reorder(main.id, "missing", false);
    store.reorder(main.id, main.id, true);
    store.reorder(main.id, other.id, true);
    store.reorder(other.id, main.id, false);
    expect(store.getSnapshot()).toBe(before);
    expect(listener).not.toHaveBeenCalled();
    expect(current.disposeRuntime).not.toHaveBeenCalled();
    store.dispose();
    const terminal = store.getSnapshot();
    store.reorder(other.id, main.id, true);
    expect(store.getSnapshot()).toBe(terminal);
    expect(listener).not.toHaveBeenCalled();
    expect(current.disposeRuntime).toHaveBeenCalledTimes(2);
  });

  it("rehomes the first reordered donor at the donor slot even when main and donor are not adjacent", () => {
    const current = setup();
    const { store } = current;
    const main = store.focused();
    const first = store.open({ name: "First" });
    const donor = store.open({ name: "Donor", kind: "audio", originSeed: "seed" });
    const last = store.open({ name: "Last" });
    store.configure(donor, { pinned: true });
    store.reorder(donor.id, main.id, true);
    store.reorder(main.id, first.id, false);
    expect(store.getSnapshot().columns.map((column) => column.id)).toEqual([donor.id, first.id, main.id, last.id]);

    expect(store.close(main)).toBe(true);
    const rehomed = store.getSnapshot().columns[0];
    expect(rehomed).toMatchObject({ id: "main", name: "Donor", kind: "audio", originSeed: "seed", pinned: true });
    expect(rehomed.view).toBe(donor.view);
    expect(rehomed.epoch).not.toBe(donor.epoch);
    expect(rehomed.runtime).not.toBe(donor.runtime);
    expect(store.getSnapshot().columns).toEqual([rehomed, first, last]);
    expect(store.focused()).toBe(last);
    expect(store.get(main)).toBeUndefined();
    expect(store.get(donor)).toBeUndefined();
    expect(current.disposeRuntime.mock.calls).toEqual([[main.runtime], [donor.runtime]]);
  });

  it.each(["close-main", "disable"])("normalizes donated pending state through cloneView on %s while retaining ordered rows and selection", (operation) => {
    const createView = vi.fn(() => ({ ...blankView(), isSearching: false }));
    const cloneView = vi.fn((view: ReturnType<typeof createView>) => ({
      ...view, results: [...view.results], selected: new Set(view.selected), loading: false, isSearching: false,
    }));
    const createRuntime = vi.fn(() => ({ controller: new AbortController() }));
    const disposeRuntime = vi.fn((runtime: TestRuntime) => runtime.controller.abort());
    const store = createResultColumns({ createView, createRuntime, disposeRuntime, cloneView });
    const main = store.focused();
    const donor = store.open({ name: "Pending donor", kind: "audio", originSeed: "seed" });
    store.setView(donor, (view) => ({
      ...view, draft: "owned query", results: [{ id: "second", tags: ["metal"] }, { id: "first", tags: ["wood"] }],
      selected: new Set(["second", "first"]), scrollTop: 123, loading: true, isSearching: true,
    }));
    const donated = store.get(donor)!;
    const observed: ReturnType<typeof store.getSnapshot>[] = [];
    store.subscribe(() => observed.push(store.getSnapshot()));
    expect(cloneView).not.toHaveBeenCalled();

    if (operation === "close-main") expect(store.close(main)).toBe(true);
    else store.setEnabled(false);
    const rehomed = store.focused();
    expect(cloneView).toHaveBeenCalledExactlyOnceWith(donated.view);
    expect(rehomed.view).not.toBe(donated.view);
    expect(rehomed.view).toMatchObject({ draft: "owned query", scrollTop: 123, loading: false, isSearching: false });
    expect(rehomed.view.results.map((row) => row.id)).toEqual(["second", "first"]);
    expect(rehomed.view.results).toEqual(donated.view.results);
    expect(rehomed.view.results).not.toBe(donated.view.results);
    expect([...rehomed.view.selected]).toEqual(["second", "first"]);
    expect(rehomed.view.selected).not.toBe(donated.view.selected);
    expect(donated.view).toMatchObject({ loading: true, isSearching: true });
    expect(rehomed).toMatchObject({ id: "main", name: "Pending donor", kind: "audio", originSeed: "seed" });
    expect(rehomed.epoch).not.toBe(donor.epoch);
    expect(rehomed.runtime).not.toBe(donor.runtime);
    expect(rehomed.runtime.controller.signal.aborted).toBe(false);
    expect(store.get(main)).toBeUndefined();
    expect(store.get(donor)).toBeUndefined();
    expect(donor.runtime.controller.signal.aborted).toBe(true);
    expect(disposeRuntime.mock.calls).toEqual([[main.runtime], [donor.runtime]]);
    expect(createView).toHaveBeenCalledTimes(2);
    expect(createRuntime).toHaveBeenCalledTimes(3);
    expect(observed).toEqual([store.getSnapshot()]);
  });

  it.each(["close-main", "disable"])("preserves the donated view reference without cloneView on %s", (operation) => {
    const { store } = setup();
    const main = store.focused();
    const donor = store.open({ name: "Donor" });
    store.setView(donor, (view) => ({ ...view, results: [{ id: "second", tags: [] }, { id: "first", tags: [] }], selected: new Set(["second"]), loading: true }));
    const donated = store.get(donor)!;

    if (operation === "close-main") expect(store.close(main)).toBe(true);
    else store.setEnabled(false);
    expect(store.focused().view).toBe(donated.view);
    expect(store.focused().view.results).toBe(donated.view.results);
    expect(store.focused().view.selected).toBe(donated.view.selected);
    expect(store.focused().view.loading).toBe(true);
  });
});

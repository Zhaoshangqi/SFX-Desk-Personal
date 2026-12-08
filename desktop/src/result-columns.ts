export interface ResultColumnHandle {
  id: string;
  epoch: object;
}

export interface ResultColumn<View, Runtime> extends ResultColumnHandle {
  name: string;
  renamed: boolean;
  pinned: boolean;
  collapsed: boolean;
  kind: string;
  originSeed?: string;
  view: View;
  runtime: Runtime;
}

interface ResultColumnsOptions<View, Runtime> {
  createView: () => View;
  createRuntime: () => Runtime;
  disposeRuntime: (runtime: Runtime) => void;
  cloneView?: (view: View) => View;
}

interface OpenResultColumn<View> {
  name: string;
  kind?: string;
  originSeed?: string;
  view?: View;
  separate?: boolean;
}

interface ResultColumnConfiguration {
  name?: string;
  pinned?: boolean;
  collapsed?: boolean;
}

export function createResultColumns<View, Runtime>(options: ResultColumnsOptions<View, Runtime>) {
  const createMain = (): ResultColumn<View, Runtime> => ({
    id: "main", epoch: {}, name: "搜索结果", renamed: false, pinned: false,
    collapsed: false, kind: "search", view: options.createView(), runtime: options.createRuntime(),
  });
  let active = true;
  let snapshot = { columns: [createMain()], focusedId: "main", enabled: true };
  const listeners = new Set<() => void>();
  const get = (handle: ResultColumnHandle) => active
    ? snapshot.columns.find((column) => column.id === handle.id && column.epoch === handle.epoch)
    : undefined;
  const focused = () => snapshot.columns.find((column) => column.id === snapshot.focusedId)!;
  const disposeColumns = (columns: ResultColumn<View, Runtime>[]) => {
    const failures: unknown[] = [];
    for (const column of columns) {
      try {
        options.disposeRuntime(column.runtime);
      } catch (reason) {
        failures.push(reason);
      }
    }
    if (failures.length) throw new AggregateError(failures, "Result column runtime cleanup failed");
  };
  const publish = (next: typeof snapshot, retired: ResultColumn<View, Runtime>[] = []) => {
    const nextFocused = next.columns.find((column) => column.id === next.focusedId && !column.collapsed)
      ?? next.columns.find((column) => !column.collapsed)
      ?? next.columns[0];
    snapshot = {
      ...next,
      focusedId: nextFocused.id,
      columns: nextFocused.collapsed ? next.columns.map((column) => column === nextFocused ? { ...column, collapsed: false } : column) : next.columns,
    };
    try {
      disposeColumns(retired);
    } finally {
      for (const listener of [...listeners]) {
        if (active && listeners.has(listener)) listener();
      }
    }
  };

  return {
    getSnapshot: () => snapshot,
    get,
    focused,
    subscribe(listener: () => void) {
      if (active) listeners.add(listener);
      return () => { listeners.delete(listener); };
    },
    focus(handle: ResultColumnHandle): boolean {
      const column = get(handle);
      if (!column) return false;
      if (snapshot.focusedId !== column.id || column.collapsed) publish({
        ...snapshot,
        focusedId: column.id,
        columns: column.collapsed ? snapshot.columns.map((entry) => entry === column ? { ...column, collapsed: false } : entry) : snapshot.columns,
      });
      return true;
    },
    setView(handle: ResultColumnHandle, update: (view: View) => View): void {
      const column = get(handle);
      if (!column) return;
      const view = update(column.view);
      const current = get(handle);
      if (!current || Object.is(current.view, view)) return;
      publish({ ...snapshot, columns: snapshot.columns.map((entry) => entry === current ? { ...current, view } : entry) });
    },
    configure(handle: ResultColumnHandle, patch: ResultColumnConfiguration): void {
      const column = get(handle);
      if (!column) return;
      const name = patch.name ?? column.name;
      const pinned = patch.pinned ?? column.pinned;
      const lastUncollapsed = !column.collapsed && snapshot.columns.filter((entry) => !entry.collapsed).length === 1;
      const collapsed = lastUncollapsed && patch.collapsed === true ? false : patch.collapsed ?? column.collapsed;
      if (name === column.name && pinned === column.pinned && collapsed === column.collapsed) return;
      const configured = { ...column, name, pinned, collapsed, renamed: column.renamed || name !== column.name };
      publish({
        ...snapshot,
        columns: snapshot.columns.map((entry) => entry === column ? configured : entry),
        focusedId: column.collapsed && !collapsed ? column.id : snapshot.focusedId,
      });
    },
    setEnabled(enabled: boolean): void {
      if (!active || snapshot.enabled === enabled) return;
      if (enabled) {
        publish({ ...snapshot, enabled });
        return;
      }
      const kept = focused();
      const main = kept.id === "main" ? kept : {
        ...kept, id: "main", epoch: {},
        view: options.cloneView ? options.cloneView(kept.view) : kept.view,
        runtime: options.createRuntime(),
      };
      const retired = snapshot.columns.filter((column) => column !== main);
      publish({
        columns: snapshot.columns.length === 1 && kept === main ? snapshot.columns : [main],
        focusedId: "main", enabled,
      }, retired);
    },
    reorder(sourceId: string, targetId: string, before: boolean): void {
      if (!active || sourceId === targetId) return;
      const source = snapshot.columns.find((column) => column.id === sourceId);
      if (!source) return;
      const columns = snapshot.columns.filter((column) => column !== source);
      const targetIndex = columns.findIndex((column) => column.id === targetId);
      if (targetIndex === -1) return;
      columns.splice(targetIndex + (before ? 0 : 1), 0, source);
      if (columns.every((column, index) => column === snapshot.columns[index])) return;
      publish({ ...snapshot, columns });
    },
    open(input: OpenResultColumn<View>): ResultColumn<View, Runtime> {
      if (!active) throw new Error("Result column store is disposed");
      const kind = input.kind ?? "search";
      const separate = snapshot.enabled || input.separate;
      const target = separate
        ? snapshot.columns.find((column) => Boolean(input.originSeed) && column.originSeed === input.originSeed && column.kind === kind && !column.pinned)
        : focused();
      const view = input.view === undefined ? options.createView() : options.cloneView ? options.cloneView(input.view) : input.view;
      const column: ResultColumn<View, Runtime> = {
        id: target?.id ?? crypto.randomUUID(), epoch: {}, name: separate ? input.name : target!.name,
        renamed: target?.renamed ?? false, pinned: target?.pinned ?? false, collapsed: false,
        kind: separate ? kind : target!.kind,
        ...(input.originSeed === undefined ? {} : { originSeed: input.originSeed }),
        view, runtime: options.createRuntime(),
      };
      const columns = target ? snapshot.columns.map((entry) => entry === target ? column : entry) : [...snapshot.columns, column];
      publish({ ...snapshot, columns, focusedId: column.id }, target ? [target] : []);
      return column;
    },
    close(handle: ResultColumnHandle, preserveOtherRuntimes = false): boolean {
      const column = get(handle);
      if (!column || column.pinned) return false;
      if (snapshot.columns.length > 1 && (preserveOtherRuntimes || column.id !== "main")) {
        const index = snapshot.columns.indexOf(column);
        const remaining = snapshot.columns.filter((entry) => entry !== column);
        publish({
          ...snapshot,
          columns: remaining,
          focusedId: preserveOtherRuntimes && snapshot.focusedId === column.id
            ? remaining[Math.min(index, remaining.length - 1)].id : snapshot.focusedId,
        }, [column]);
        return true;
      }
      const donor = snapshot.columns.find((entry) => entry !== column);
      const main = donor ? {
        ...donor, id: "main", epoch: {},
        view: options.cloneView ? options.cloneView(donor.view) : donor.view,
        runtime: options.createRuntime(),
      } : createMain();
      publish({
        ...snapshot,
        columns: donor ? snapshot.columns.filter((entry) => entry !== column).map((entry) => entry === donor ? main : entry) : [main],
        focusedId: snapshot.focusedId === donor?.id ? "main" : snapshot.focusedId,
      }, donor ? [column, donor] : [column]);
      return true;
    },
    dispose(): void {
      if (!active) return;
      active = false;
      listeners.clear();
      disposeColumns(snapshot.columns);
    },
  };
}

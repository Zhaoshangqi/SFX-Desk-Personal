import type { SearchOptions } from "./organization-model";

export interface LibraryScopeState {
  activeId: string | null;
  workspaces: { id: string; name: string; libraryIds: string[] }[];
}

export function workspaceFilters(state: LibraryScopeState, filters: SearchOptions["filters"] = {}): SearchOptions["filters"] {
  const next = { ...filters };
  delete next.libraryIds;
  if (state.activeId !== null) {
    const group = state.workspaces.find((entry) => entry.id === state.activeId);
    if (!group) throw new Error("当前工作区不存在，请重新选择；未扩大到全部库");
    next.libraryIds = [...new Set(group.libraryIds)].sort();
  }
  return next;
}

export function matchesWorkspace(state: LibraryScopeState, options: SearchOptions) {
  const current = workspaceFilters(state).libraryIds;
  const executed = options.filters.libraryIds;
  return JSON.stringify(current) === JSON.stringify(Array.isArray(executed) ? [...executed].sort() : executed);
}

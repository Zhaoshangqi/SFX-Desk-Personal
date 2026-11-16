import { useCallback, useEffect, useLayoutEffect, useMemo, useSyncExternalStore } from "react";
import type { DesktopApi } from "./lib/backend";

export interface LibraryWorkspace {
  id: string;
  name: string;
  libraryIds: string[];
}

export interface WorkspaceState {
  workspaces: LibraryWorkspace[];
  activeId: string | null;
}

export interface SaveWorkspaceInput {
  id?: string;
  name: string;
  library_ids: string[];
}

export type LibraryWorkspacesApi = Pick<DesktopApi, "request">;

export interface LibraryWorkspacesResult {
  state: WorkspaceState;
  ready: boolean;
  busy: boolean;
  pending: boolean;
  error: string | null;
  activeGroup: LibraryWorkspace | null;
  ensureReady: () => Promise<WorkspaceState>;
  retry: () => Promise<WorkspaceState>;
  save: (input: SaveWorkspaceInput) => Promise<WorkspaceState>;
  remove: (workspaceId: string) => Promise<WorkspaceState>;
  select: (workspaceId: string | null) => Promise<WorkspaceState>;
}

interface WorkspaceSnapshot {
  state: WorkspaceState;
  ready: boolean;
  pending: boolean;
  error: string | null;
}

function validText(value: unknown): value is string {
  return typeof value === "string" && value.trim().length > 0;
}

function parseWorkspaceState(response: unknown): WorkspaceState {
  const invalid = () => new Error("工作区响应无效，请重试读取工作区");
  if (!response || typeof response !== "object" || !("workspaces" in response) || !Array.isArray(response.workspaces)
    || !("activeId" in response) || !(response.activeId === null || validText(response.activeId))) throw invalid();
  const ids = new Set<string>();
  const workspaces = response.workspaces.map((entry: unknown): LibraryWorkspace => {
    if (!entry || typeof entry !== "object" || !("id" in entry) || !validText(entry.id)
      || !("name" in entry) || !validText(entry.name) || !("libraryIds" in entry)
      || !Array.isArray(entry.libraryIds) || !entry.libraryIds.every(validText)
      || ids.has(entry.id) || new Set(entry.libraryIds).size !== entry.libraryIds.length) throw invalid();
    ids.add(entry.id);
    return { id: entry.id, name: entry.name, libraryIds: [...entry.libraryIds] };
  });
  if (response.activeId !== null && !ids.has(response.activeId)) throw invalid();
  return { workspaces, activeId: response.activeId };
}

function createWorkspaceController(api: LibraryWorkspacesApi | null | undefined) {
  let active = false;
  let snapshot: WorkspaceSnapshot = { state: { workspaces: [], activeId: null }, ready: false, pending: false, error: null };
  let operation: { key: string; promise: Promise<WorkspaceState> } | null = null;
  const listeners = new Set<() => void>();
  const expired = () => new Error("工作区请求所属生命周期已失效");
  const publish = (next: WorkspaceSnapshot) => { snapshot = next; listeners.forEach((listener) => listener()); };
  const start = (method: string, params?: Record<string, unknown>): Promise<WorkspaceState> => {
    if (!active) return Promise.reject(expired());
    const key = JSON.stringify([method, params]);
    if (operation) return operation.key === key ? operation.promise : Promise.reject(new Error("已有工作区操作进行中，请等待完成"));
    const loading = method === "list_workspaces";
    if (!loading && !snapshot.ready) return Promise.reject(new Error("请先重试读取工作区，再进行修改"));
    const promise = Promise.resolve().then(() => {
      if (!active) throw expired();
      if (!api?.request) {
        if (loading) return null;
        throw new Error("当前 API 不支持修改工作区");
      }
      return params === undefined ? api.request<unknown>(method) : api.request<unknown>(method, params);
    }).then((response) => {
      if (!active) throw expired();
      const state = loading && response === null ? { workspaces: [], activeId: null } : parseWorkspaceState(response);
      operation = null;
      publish({ state, ready: true, pending: false, error: null });
      return state;
    }).catch((reason: unknown) => {
      if (!active) throw expired();
      const error = reason instanceof Error ? reason : new Error(String(reason));
      operation = null;
      publish({ ...snapshot, ready: false, pending: false, error: error.message });
      throw error;
    });
    operation = { key, promise };
    publish({ ...snapshot, pending: true, error: null });
    return promise;
  };
  const ensureReady = (): Promise<WorkspaceState> => {
    if (!active) return Promise.reject(expired());
    return operation?.promise ?? (snapshot.ready ? Promise.resolve(snapshot.state) : start("list_workspaces"));
  };
  return {
    getSnapshot: () => snapshot,
    subscribe: (listener: () => void) => { listeners.add(listener); return () => { listeners.delete(listener); }; },
    activate: () => { active = true; return () => { active = false; }; },
    ensureReady,
    retry: () => active ? operation?.promise ?? start("list_workspaces") : Promise.reject(expired()),
    save: (input: SaveWorkspaceInput) => {
      if (!active) return Promise.reject(expired());
      if (!validText(input.name) || (input.id !== undefined && !validText(input.id))
        || !Array.isArray(input.library_ids) || !input.library_ids.every(validText)) return Promise.reject(new Error("请填写有效的工作区名称和素材库 ID"));
      return start("save_workspace", { ...(input.id === undefined ? {} : { id: input.id }), name: input.name.trim(), library_ids: [...new Set(input.library_ids)] });
    },
    remove: (workspaceId: string) => start("delete_workspace", { workspace_id: workspaceId }),
    select: (workspaceId: string | null) => start("select_workspace", { workspace_id: workspaceId }),
  };
}

export function useLibraryWorkspaces(api: LibraryWorkspacesApi | null | undefined, owner?: unknown): LibraryWorkspacesResult {
  const controller = useMemo(() => createWorkspaceController(api), [api, owner]);
  const snapshot = useSyncExternalStore(controller.subscribe, controller.getSnapshot, controller.getSnapshot);
  const ensureReady = useCallback(() => controller.ensureReady(), [controller]);
  useLayoutEffect(() => controller.activate(), [controller]);
  useEffect(() => { void ensureReady().catch(() => undefined); }, [ensureReady]);
  return {
    ...snapshot,
    busy: snapshot.pending,
    activeGroup: snapshot.ready ? snapshot.state.workspaces.find((workspace) => workspace.id === snapshot.state.activeId) ?? null : null,
    ensureReady,
    retry: controller.retry,
    save: controller.save,
    remove: controller.remove,
    select: controller.select,
  };
}

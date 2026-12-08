import type { SavedSearchNode, SearchNodeUpdate, SearchTreeDeletion, SearchTreeResponse } from "./contracts";
import type { DesktopApi } from "./lib/backend";
import { canonicalSearchOptions, isScopedSimilaritySort, searchKey, type SearchNode } from "./search-model";

export interface SearchTreeState {
  nodes: SearchNode[];
  status: "loading" | "supported" | "unsupported" | "failed";
  error: string | null;
  limits?: SearchTreeResponse["limits"];
  loadedActiveId?: string | null;
}

export interface SearchTreeReservation {
  consume: () => void;
  release: () => void;
}

const maxUnsavedNodes = 100;

function savedDescriptor(value: unknown): SavedSearchNode {
  if (!value || typeof value !== "object") throw new Error("搜索树未返回有效保存确认");
  const node = value as SavedSearchNode;
  if (typeof node.id !== "string" || !node.id || (node.parentId !== null && typeof node.parentId !== "string") || typeof node.title !== "string" || typeof node.collapsed !== "boolean"
    || !Number.isInteger(node.offset) || node.offset < 0 || !Number.isInteger(node.total) || node.total < 0
    || (node.selectedId !== null && (!Number.isSafeInteger(node.selectedId) || node.selectedId < 0)) || !Number.isFinite(node.scrollTop) || node.scrollTop < 0
    || typeof node.createdAt !== "string" || typeof node.updatedAt !== "string" || !node.options || typeof node.options.query !== "string"
    || !["hybrid", "keyword", "semantic", "audio"].includes(node.options.mode)
    || (!["relevance", "name", "duration", "random"].includes(node.options.sort) && !isScopedSimilaritySort(node.options.sort))
    || !node.options.filters || typeof node.options.filters !== "object" || Array.isArray(node.options.filters)
    || Object.entries(node.options.filters).some(([key, value]) => key === "libraryIds"
      ? !Array.isArray(value) || value.length > 500 || new Set(value).size !== value.length || value.some((id) => typeof id !== "string" || !id.trim() || id !== id.trim() || id.length > 200 || id.includes("\0"))
      : value !== null && typeof value !== "string" && typeof value !== "boolean" && (typeof value !== "number" || !Number.isFinite(value)))) throw new Error("搜索树描述符无效，未确认保存");
  return { ...node, options: canonicalSearchOptions(node.options) };
}

function loadedTree(value: unknown): SearchTreeResponse | null {
  if (value == null || value === "unsupported" || (typeof value === "object" && !Array.isArray(value) && !("version" in value))) return null;
  const tree = value as SearchTreeResponse;
  if (tree.version !== 1 || !Array.isArray(tree.nodes) || !tree.limits || typeof tree.limits !== "object" || (tree.activeId !== null && typeof tree.activeId !== "string")) throw new Error("搜索树列表格式或版本无效");
  const maximums = { maxNodes: 32, maxRows: 2000000, maxBytes: 134217728 };
  if (Array.isArray(tree.limits) || Object.entries(maximums).some(([field, maximum]) => !Number.isSafeInteger(tree.limits[field]) || tree.limits[field] <= 0 || tree.limits[field] > maximum) || tree.nodes.length > tree.limits.maxNodes) throw new Error("搜索树容量限制无效或节点数超过上限");
  const nodes = tree.nodes.map(savedDescriptor);
  const ids = new Set(nodes.map((node) => node.id));
  if (ids.size !== nodes.length || (tree.activeId !== null && !ids.has(tree.activeId))) throw new Error("搜索树节点或活动节点无效");
  for (const node of nodes) {
    const ancestors = new Set([node.id]);
    let parentId = node.parentId;
    while (parentId !== null) {
      if (!ids.has(parentId) || ancestors.has(parentId)) throw new Error("搜索树父子关系无效");
      ancestors.add(parentId);
      parentId = nodes.find((parent) => parent.id === parentId)!.parentId;
    }
  }
  return { ...tree, nodes };
}

export function createSearchTreeController(request: DesktopApi["request"], publish: (state: SearchTreeState) => void) {
  let state: SearchTreeState = { nodes: [], status: "loading", error: null };
  let disposed = false;
  let loading = 0;
  let running = false;
  let activeId: string | null = null;
  let revision = 0;
  let reserved = 0;
  const dirty = new Map<string, { patch: SearchNodeUpdate; revision: number; failed: boolean }>();
  const saveAttempts = new Set<string>();
  const deletions: { id: string; resolve: (value: SearchTreeDeletion | null) => void }[] = [];
  const emit = () => { if (!disposed) publish({ ...state, nodes: [...state.nodes] }); };
  const change = (id: string, patch: Partial<SearchNode>) => { state.nodes = state.nodes.map((node) => node.id === id ? { ...node, ...patch } : node); emit(); };
  const descendants = (id: string) => {
    const ids = new Set([id]);
    for (let pass = 0; pass < state.nodes.length; pass++) for (const node of state.nodes) if (node.parentId && ids.has(node.parentId)) ids.add(node.id);
    return ids;
  };
  const fromSaved = (descriptor: SavedSearchNode): SearchNode => ({ ...descriptor, key: searchKey(descriptor.options, descriptor.parentId), sessionId: "", durable: true, persistence: "saved" });
  const markDirty = (id: string, patch: SearchNodeUpdate) => { dirty.set(id, { patch: { ...dirty.get(id)?.patch, ...patch }, revision: ++revision, failed: false }); };
  const pump = async () => {
    if (disposed || running || state.status !== "supported" || !request) return;
    running = true;
    try {
      while (!disposed) {
        const deletion = deletions.shift();
        if (deletion) {
          try {
            const target = state.nodes.find((node) => node.id === deletion.id);
            const ids = descendants(deletion.id);
            let result: SearchTreeDeletion = { deletedIds: [...ids], activeId: activeId && ids.has(activeId) ? null : activeId };
            if (target?.durable || saveAttempts.has(deletion.id)) {
              try { result = await request<SearchTreeDeletion>("delete_search_node", { node_id: deletion.id }); }
              catch (reason) {
                if (disposed) { deletion.resolve(null); return; }
                const reconciled = loadedTree(await request("list_search_nodes"));
                if (!reconciled || reconciled.nodes.some((node) => ids.has(node.id))) throw reason;
                result = { deletedIds: [...ids], activeId: reconciled.activeId };
              }
            }
            if (disposed) { deletion.resolve(null); return; }
            if (!result || !Array.isArray(result.deletedIds) || !result.deletedIds.includes(deletion.id) || result.deletedIds.some((id) => typeof id !== "string") || (result.activeId !== null && typeof result.activeId !== "string")) throw new Error("删除搜索分支未返回有效确认");
            const removed = new Set([...result.deletedIds, ...ids]);
            state.nodes = state.nodes.filter((node) => !removed.has(node.id));
            for (const id of removed) { dirty.delete(id); saveAttempts.delete(id); }
            if (activeId && removed.has(activeId)) activeId = null;
            state.error = null;
            emit();
            deletion.resolve({ ...result, deletedIds: [...removed] });
          } catch (reason) {
            if (!disposed) {
              const ids = descendants(deletion.id);
              state.nodes = state.nodes.map((node) => ids.has(node.id) ? { ...node, deleting: false } : node);
              state.error = `删除搜索分支失败：${String(reason)}`;
              emit();
            }
            deletion.resolve(null);
          }
          continue;
        }
        const updateNode = state.nodes.find((node) => node.durable && !node.deleting && dirty.has(node.id) && !dirty.get(node.id)!.failed);
        if (updateNode) {
          const pending = dirty.get(updateNode.id)!;
          change(updateNode.id, { persistence: "saving", persistenceError: undefined });
          try {
            const patch = { ...pending.patch };
            if (patch.active && activeId !== updateNode.id) delete patch.active;
            const descriptor = savedDescriptor(await request("update_search_node", { node_id: updateNode.id, ...patch }));
            if (disposed) return;
            if (descriptor.id !== updateNode.id) throw new Error("搜索节点更新确认 ID 不一致");
            if (dirty.get(updateNode.id)?.revision === pending.revision) dirty.delete(updateNode.id);
            change(updateNode.id, { updatedAt: descriptor.updatedAt, persistence: dirty.has(updateNode.id) ? "saving" : "saved", persistenceError: undefined });
          } catch (reason) {
            if (disposed) return;
            if (dirty.get(updateNode.id)?.revision === pending.revision) dirty.set(updateNode.id, { ...pending, failed: true });
            change(updateNode.id, { persistence: "failed", persistenceError: String(reason) });
          }
          continue;
        }
        for (const node of state.nodes) {
          if (node.durable || node.deleting || node.persistence !== "saving" || !node.parentId) continue;
          const parent = state.nodes.find((entry) => entry.id === node.parentId);
          if (!parent || (!parent.durable && parent.persistence !== "saving")) change(node.id, { persistence: "retryable", persistenceError: "请先重试保存父搜索，再保存此分支" });
        }
        const node = state.nodes.find((entry) => !entry.durable && !entry.deleting && entry.persistence === "saving" && (!entry.parentId || state.nodes.some((parent) => parent.id === entry.parentId && parent.durable && !parent.deleting)));
        if (!node) break;
        try {
          saveAttempts.add(node.id);
          const descriptor = savedDescriptor(await request("save_search_node", { node_id: node.id, session_id: node.sessionId, parent_id: node.parentId }));
          if (disposed) return;
          if (descriptor.id !== node.id || descriptor.parentId !== node.parentId) throw new Error("搜索节点保存确认 ID 或父节点不一致");
          const current = state.nodes.find((entry) => entry.id === node.id);
          if (!current) continue;
          change(node.id, { ...descriptor, ...current, options: descriptor.options, key: searchKey(descriptor.options, descriptor.parentId), title: current.title ?? descriptor.title, createdAt: descriptor.createdAt, updatedAt: descriptor.updatedAt, durable: true, persistence: dirty.has(node.id) ? "saving" : "saved", persistenceError: undefined });
          for (const child of state.nodes) if (child.parentId === node.id && child.persistence === "retryable") change(child.id, { persistence: "saving", persistenceError: undefined });
        } catch (reason) {
          if (disposed) return;
          change(node.id, { persistence: "failed", persistenceError: String(reason) });
        }
      }
    } finally { running = false; }
  };
  const load = async (): Promise<SearchTreeResponse | null> => {
    const sequence = ++loading;
    state.status = "loading"; state.error = null; emit();
    try {
      const tree = request ? loadedTree(await request("list_search_nodes")) : null;
      if (disposed || sequence !== loading) return null;
      if (!tree) {
        state.status = "unsupported";
        state.nodes = state.nodes.map((node) => ({ ...node, persistence: "temporary" }));
      } else {
        state.status = "supported"; state.limits = tree.limits; state.loadedActiveId = tree.activeId;
        const localIds = new Set(state.nodes.map((node) => node.id));
        state.nodes = [...tree.nodes.filter((node) => !localIds.has(node.id)).map(fromSaved), ...state.nodes.map((node) => !node.durable && node.persistence === "retryable" && !node.persistenceError ? { ...node, persistence: "saving" as const } : node)];
      }
      emit(); void pump();
      return tree;
    } catch (reason) {
      if (disposed || sequence !== loading) return null;
      state.status = "failed";
      state.error = `搜索树加载失败：${String(reason)}`;
      state.nodes = state.nodes.map((node) => ({ ...node, persistence: "retryable" }));
      emit(); return null;
    }
  };
  return {
    load,
    reserve(count = 1): SearchTreeReservation | null {
      if (disposed) return null;
      if (state.status !== "unsupported" && state.nodes.filter((node) => !node.durable).length + reserved + count > maxUnsavedNodes) {
        state.error = "未保存搜索节点已达 100 条容量上限；请重试保存或删除分支后再搜索。未执行新查询，现有节点保留。"; emit(); return null;
      }
      let remaining = count;
      reserved += count;
      return {
        consume() { if (remaining > 0) { remaining--; reserved--; } },
        release() { reserved -= remaining; remaining = 0; },
      };
    },
    add(node: SearchNode) {
      if (disposed || (node.parentId && state.status !== "unsupported" && !state.nodes.some((entry) => entry.id === node.parentId && !entry.deleting))) return false;
      if (state.status !== "unsupported" && state.nodes.filter((entry) => !entry.durable).length >= maxUnsavedNodes) {
        state.error = "未保存搜索节点已达 100 条容量上限，请删除分支或重试保存；现有节点未丢弃。"; emit(); return false;
      }
      const persistence = state.status === "unsupported" ? "temporary" : state.status === "failed" ? "retryable" : "saving";
      state.nodes = [...state.nodes, { ...node, persistence }];
      if (state.status === "unsupported") state.nodes = state.nodes.slice(-32);
      emit(); void pump(); return true;
    },
    update(id: string, patch: SearchNodeUpdate) {
      const node = state.nodes.find((entry) => entry.id === id);
      if (disposed || !node || node.deleting) return;
      const local: Partial<SearchNode> = {};
      for (const field of ["title", "collapsed", "offset"] as const) if (field in patch) Object.assign(local, { [field]: patch[field] });
      if ("selected_id" in patch) local.selectedId = patch.selected_id!;
      if ("scroll_top" in patch) local.scrollTop = patch.scroll_top!;
      if (patch.active) activeId = id;
      if (state.status !== "unsupported") markDirty(id, patch);
      change(id, local); void pump();
    },
    session(id: string, sessionId: string) { change(id, { sessionId }); },
    retry(id: string) {
      const node = state.nodes.find((entry) => entry.id === id);
      if (!node || node.deleting || disposed) return;
      const pending = dirty.get(id);
      if (pending) pending.failed = false;
      change(id, { persistence: "saving", persistenceError: undefined });
      if (state.status === "failed") void load(); else void pump();
    },
    remove(id: string): Promise<SearchTreeDeletion | null> {
      if (disposed || state.nodes.some((node) => node.id === id && node.deleting)) return Promise.resolve(null);
      const ids = descendants(id);
      if (state.status === "unsupported") {
        state.nodes = state.nodes.filter((node) => !ids.has(node.id)); emit();
        return Promise.resolve({ deletedIds: [...ids], activeId: activeId && ids.has(activeId) ? null : activeId });
      }
      if (state.status !== "supported") return Promise.resolve(null);
      state.nodes = state.nodes.map((node) => ids.has(node.id) ? { ...node, deleting: true } : node); emit();
      return new Promise((resolve) => { deletions.push({ id, resolve }); void pump(); });
    },
    dispose() { disposed = true; for (const deletion of deletions.splice(0)) deletion.resolve(null); },
  };
}

import { revealHistoryActions } from "./test/history-actions";
import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { renderWithHistory as render } from "./test/render-with-history";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import SearchTree from "./SearchTree";
import type { SavedSearchNode, SearchTreeResponse } from "./contracts";
import type { DesktopApi } from "./lib/backend";
import { emptyOrganization, type SearchOptions } from "./organization-model";
import { nodeParentRequest, nodeSnapshotRequest, searchKey, type SearchNode } from "./search-model";
import { createSearchTreeController, type SearchTreeState } from "./search-tree-controller";

const options: SearchOptions = { query: "executed", mode: "keyword", sort: "name", filters: {} };
const limits = { maxNodes: 32, maxRows: 2_000_000, maxBytes: 134_217_728 };
const descriptor = (id: string, parentId: string | null = null): SavedSearchNode => ({
  id, parentId, options: structuredClone(options), title: id, collapsed: false,
  offset: 0, total: 401, selectedId: null, scrollTop: 0,
  createdAt: "2026-09-08T00:00:00Z", updatedAt: "2026-09-08T00:00:00Z",
});
const node = (id: string, parentId: string | null = null): SearchNode => ({
  ...descriptor(id, parentId), key: searchKey(options, parentId), sessionId: `live-${id}`,
});

it.each([{ isComposing: true }, { keyCode: 229 }])("does not commit a search rename on IME Enter %s", (composition) => {
  const onUpdate = vi.fn();
  render(<SearchTree state={{ status: "supported", nodes: [node("root")], error: null }} activeId="root" searching={false} onRestore={vi.fn()} onRefresh={vi.fn()} onUpdate={onUpdate} onRetry={vi.fn()} onReload={vi.fn()} onDelete={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "重命名搜索 root" }));
  const input = screen.getByRole("textbox", { name: "搜索节点名称 root" });
  fireEvent.change(input, { target: { value: "金属" } });
  fireEvent.keyDown(input, { key: "Enter", ...composition });
  expect(onUpdate).not.toHaveBeenCalled();
  expect(input).toBeInTheDocument();
  fireEvent.keyDown(input, { key: "Enter" });
  expect(onUpdate).toHaveBeenCalledWith("root", { title: "金属" });
});
const listing = (nodes: SavedSearchNode[] = [], activeId: string | null = null): SearchTreeResponse => ({ version: 1, nodes, activeId, limits });
function deferred<Value = unknown>() {
  let resolve!: (value: Value) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<Value>((accept, fail) => { resolve = accept; reject = fail; });
  return { promise, resolve, reject };
}
const flush = async () => { for (let count = 0; count < 250; count++) await Promise.resolve(); };
type Params = Record<string, unknown>;
type Handler = (params: Params) => unknown;
const cleanups: (() => void)[] = [];
afterEach(() => { for (const check of cleanups.splice(0)) check(); });

function backend(initial: SavedSearchNode[] = [], handlers: Record<string, Handler> = {}) {
  const saved = new Map(initial.map((entry) => [entry.id, structuredClone(entry)]));
  const sessions = new Map<string, SearchOptions>();
  const unexpected: string[] = [];
  let activeId: string | null = null;
  let serial = 0;
  const requireNode = (id: unknown) => {
    const result = saved.get(String(id));
    if (!result) throw new Error(`unknown node: ${String(id)}`);
    return result;
  };
  const reply = (sessionId: string) => ({ sessionId, results: [], total: 401, hasMore: true, warning: null, elapsedMs: 1, totalIsExact: true });
  const defaults: Record<string, Handler> = {
    list_workspaces: () => ({ workspaces: [], activeId: null }),
    search_result_facets: () => null,
    list_search_nodes: () => listing([...saved.values()], activeId),
    save_search_node: (params) => {
      const allowed = ["node_id", "session_id", "parent_id"];
      if (Object.keys(params).some((field) => !allowed.includes(field))) throw new Error("unexpected save payload");
      if (params.parent_id !== null) requireNode(params.parent_id);
      const id = String(params.node_id);
      const snapshot = sessions.get(String(params.session_id));
      if (!snapshot && params.session_id !== `live-${id}`) throw new Error("unknown accepted session");
      const value = saved.get(id) ?? { ...descriptor(id, params.parent_id as string | null), options: snapshot ?? structuredClone(options) };
      saved.set(id, value);
      return structuredClone(value);
    },
    update_search_node: (params) => {
      const value = requireNode(params.node_id);
      for (const field of ["title", "collapsed", "offset"] as const) if (field in params) Object.assign(value, { [field]: params[field] });
      if ("selected_id" in params) value.selectedId = params.selected_id as number | null;
      if ("scroll_top" in params) value.scrollTop = params.scroll_top as number;
      if (params.active) activeId = value.id;
      return structuredClone(value);
    },
    delete_search_node: (params) => {
      requireNode(params.node_id);
      const removed = new Set([String(params.node_id)]);
      for (let count = 0; count < saved.size; count++) for (const entry of saved.values()) if (entry.parentId && removed.has(entry.parentId)) removed.add(entry.id);
      for (const id of removed) saved.delete(id);
      if (activeId && removed.has(activeId)) activeId = null;
      return { deletedIds: [...removed], activeId };
    },
    search: (params) => {
      if (params.tree_node_id) {
        requireNode(params.tree_node_id);
        if (Object.keys(params).some((field) => !["tree_node_id", "limit", "offset"].includes(field))) throw new Error("mixed restore and new query");
        return reply(`restored-${String(params.tree_node_id)}`);
      }
      if (params.within_tree_node_id) requireNode(params.within_tree_node_id);
      const sessionId = `accepted-${++serial}`;
      sessions.set(sessionId, { query: String(params.query ?? ""), mode: String(params.mode ?? "hybrid"), sort: String(params.sort ?? "relevance"), filters: (params.filters ?? {}) as SearchOptions["filters"] });
      return reply(sessionId);
    },
    organization: () => emptyOrganization,
    jobs: () => [],
    facets: () => ({ categories: [], history: [] }),
    health: () => ({ files: 0, vectors: 0, freeBytes: 0 }),
  };
  const request = vi.fn(async (method: string, params: Params = {}) => {
    if (Object.hasOwn(handlers, method)) return handlers[method](params);
    if (Object.hasOwn(defaults, method)) return defaults[method](params);
    unexpected.push(method);
    throw new Error(`UNEXPECTED RPC: ${method}`);
  });
  cleanups.push(() => expect(unexpected, "No swallowed unexpected RPCs").toEqual([]));
  const api = {
    request, listLibraries: vi.fn(async () => []),
    inspectSoundSeekerIndex: async () => ({ detected: false, libraries: [] }),
    toAssetUrl: (path: string) => path,
    searchAudio: async () => { unexpected.push("searchAudio"); throw new Error("unexpected legacy fallback"); },
  } as unknown as DesktopApi;
  const calls = (method: string) => request.mock.calls.filter(([called]) => called === method).map(([, params]) => params ?? {});
  return { api, request, saved, defaults, handlers, calls };
}
function controller(initial: SavedSearchNode[] = [], handlers: Record<string, Handler> = {}) {
  const server = backend(initial, handlers);
  let state: SearchTreeState = { nodes: [], status: "loading", error: null };
  const publish = vi.fn((next: SearchTreeState) => { state = next; });
  const control = createSearchTreeController(server.api.request, publish);
  cleanups.push(() => control.dispose());
  return { ...server, control, publish, state: () => state };
}

describe("independent persistent search tree review", () => {
  it.each([
    ["missing parent", listing([descriptor("child", "absent")])],
    ["self cycle", listing([descriptor("root", "root")])],
    ["two node cycle", listing([descriptor("root", "child"), descriptor("child", "root")])],
    ["duplicate IDs", listing([descriptor("root"), descriptor("root")])],
    ["absent active ID", listing([], "missing")],
    ["negative offset", listing([{ ...descriptor("root"), offset: -1 }])],
    ["nonfinite scroll", listing([{ ...descriptor("root"), scrollTop: Infinity }])],
    ["unknown query mode", listing([{ ...descriptor("root"), options: { ...options, mode: "corrupt" } }])],
    ["array filters", listing([{ ...descriptor("root"), options: { ...options, filters: [] as unknown as SearchOptions["filters"] } }])],
    ["negative selected ID", listing([{ ...descriptor("root"), selectedId: -1 }])],
    ["over node limit", listing(Array.from({ length: 33 }, (_, index) => descriptor(`root-${index}`)))],
    ["invalid advertised limits", { ...listing(), limits: { maxNodes: -1, maxRows: NaN, maxBytes: "corrupt" } }],
  ])("fails closed on %s rather than presenting saved nodes", async (_label, tree) => {
    const test = controller([], { list_search_nodes: () => tree });
    await test.control.load();
    expect(test.state().status).toBe("failed");
    expect(test.state().nodes).toEqual([]);
    expect(test.calls("search")).toEqual([]);
  });

  it("serializes saves and leaves children blocked after committed parent save loses acknowledgment", async () => {
    const pending = deferred();
    const test = controller([], { save_search_node: () => pending.promise });
    await test.control.load();
    test.control.add(node("parent"));
    test.control.add(node("child", "parent"));
    expect(test.calls("save_search_node")).toHaveLength(1);
    test.defaults.save_search_node(test.calls("save_search_node")[0]);
    pending.reject(new Error("committed, acknowledgment lost"));
    await flush();
    expect(test.state().nodes.map((entry) => entry.persistence)).toEqual(["failed", "retryable"]);
    delete test.handlers.save_search_node;
    test.control.retry("parent");
    await flush();
    expect(test.calls("save_search_node")).toEqual([
      { node_id: "parent", session_id: "live-parent", parent_id: null },
      { node_id: "parent", session_id: "live-parent", parent_id: null },
      { node_id: "child", session_id: "live-child", parent_id: "parent" },
    ]);
    expect(test.state().nodes.map((entry) => entry.persistence)).toEqual(["saved", "saved"]);
    expect([...test.saved.keys()]).toEqual(["parent", "child"]);
  });

  it("delete after a lost save acknowledgment also deletes the committed server node", async () => {
    const test = controller();
    test.handlers.save_search_node = (params) => {
      test.defaults.save_search_node(params);
      throw new Error("committed, acknowledgment lost");
    };
    await test.control.load(); test.control.add(node("ghost")); await flush();
    expect(test.saved.has("ghost")).toBe(true);
    expect(test.state().nodes[0].persistence).toBe("failed");
    await test.control.remove("ghost");
    expect(test.saved.has("ghost"), "Deletion must not report success while durable data will reappear after restart").toBe(false);
    expect(test.state().nodes).toEqual([]);
  });

  it("deletes local unsaved descendants with their acknowledged durable parent", async () => {
    const held = deferred();
    const test = controller([descriptor("root")], { update_search_node: () => held.promise });
    await test.control.load(); test.control.update("root", { active: true });
    test.control.add(node("unsaved", "root"));
    const deletion = test.control.remove("root");
    held.resolve(descriptor("root"));
    const result = await deletion;
    expect(result?.deletedIds).toContain("unsaved");
    expect(test.state().nodes).toEqual([]);
  });

  it("retry of failed presentation state is an update, never a snapshot save or inference", async () => {
    const test = controller([descriptor("root")]);
    test.handlers.update_search_node = (params) => {
      test.defaults.update_search_node(params);
      throw new Error("update committed, ack lost");
    };
    await test.control.load();
    test.control.update("root", { title: "renamed", collapsed: true, selected_id: 7, scroll_top: 60, offset: 200, active: true });
    await flush();
    expect(test.state().nodes[0].persistence).toBe("failed");
    delete test.handlers.update_search_node; test.control.retry("root"); await flush();
    expect(test.calls("update_search_node")[1]).toEqual(test.calls("update_search_node")[0]);
    expect(test.calls("save_search_node")).toEqual([]); expect(test.calls("search")).toEqual([]);
    expect(test.state().nodes[0]).toMatchObject({ title: "renamed", collapsed: true, selectedId: 7, scrollTop: 60, offset: 200, persistence: "saved" });
  });

  it("does not let an older update receipt reorder or overwrite newer edits", async () => {
    const held = deferred();
    const test = controller([descriptor("root")], { update_search_node: () => held.promise });
    await test.control.load();
    test.control.update("root", { title: "old", selected_id: 7 });
    test.control.update("root", { title: "new", selected_id: 8, scroll_top: 81 });
    delete test.handlers.update_search_node;
    held.resolve({ ...descriptor("root"), title: "old", selectedId: 7 }); await flush();
    expect(test.calls("update_search_node")).toHaveLength(2);
    expect(test.state().nodes[0]).toMatchObject({ title: "new", selectedId: 8, scrollTop: 81, persistence: "saved" });
    expect(test.saved.get("root")).toMatchObject({ title: "new", selectedId: 8 });
  });

  it("retrying an old active update cannot steal the newer active node", async () => {
    const held = deferred();
    const test = controller([descriptor("old"), descriptor("new")], { update_search_node: () => held.promise });
    await test.control.load();
    test.control.update("old", { active: true });
    test.control.update("new", { active: true });
    delete test.handlers.update_search_node;
    held.reject(new Error("old active update acknowledgment lost")); await flush();
    test.control.retry("old"); await flush();
    expect(test.calls("update_search_node")).toEqual([
      { node_id: "old", active: true }, { node_id: "new", active: true }, { node_id: "old" },
    ]);
    expect((test.defaults.list_search_nodes({}) as SearchTreeResponse).activeId).toBe("new");
  });

  it("malformed save and update acknowledgments never silently become saved", async () => {
    for (const method of ["save_search_node", "update_search_node"]) {
      for (const receipt of [undefined, null, {}, descriptor("wrong")]) {
        const test = controller(method === "update_search_node" ? [descriptor("root")] : [], { [method]: () => receipt });
        await test.control.load();
        if (method === "save_search_node") test.control.add(node("root"));
        else test.control.update("root", { title: "changed" });
        await flush();
        expect(test.state().nodes[0].persistence).toBe("failed");
        expect(test.calls(method)).toHaveLength(1);
      }
    }
  });

  it("a delete failure preserves hierarchy and can be retried without inference", async () => {
    const test = controller([descriptor("root"), descriptor("child", "root")], { delete_search_node: () => { throw new Error("disk failed"); } });
    await test.control.load();
    expect(await test.control.remove("root")).toBeNull();
    expect(test.state().nodes.map((entry) => [entry.id, entry.deleting])).toEqual([["root", false], ["child", false]]);
    expect(test.state().error).toContain("disk failed");
    delete test.handlers.delete_search_node;
    expect((await test.control.remove("root"))?.deletedIds).toEqual(["root", "child"]);
    expect(test.state().nodes).toEqual([]); expect(test.calls("search")).toEqual([]);
  });

  it.each(["list_search_nodes", "save_search_node", "update_search_node", "delete_search_node"])("disposal suppresses late %s publication", async (method) => {
    const held = deferred();
    const test = controller(method === "save_search_node" ? [] : [descriptor("root")]);
    let operation: Promise<unknown> | undefined;
    if (method !== "list_search_nodes") await test.control.load();
    test.handlers[method] = () => held.promise;
    if (method === "list_search_nodes") operation = test.control.load();
    if (method === "save_search_node") test.control.add(node("root"));
    if (method === "update_search_node") test.control.update("root", { title: "pending" });
    if (method === "delete_search_node") operation = test.control.remove("root");
    test.control.dispose();
    const count = test.publish.mock.calls.length;
    held.resolve(method === "list_search_nodes" ? listing([descriptor("root")]) : method === "delete_search_node" ? { deletedIds: ["root"], activeId: null } : descriptor("root"));
    await operation; await flush();
    expect(test.publish).toHaveBeenCalledTimes(count);
  });

  it("preserves failed snapshots and visibly rejects admission at unsaved capacity", async () => {
    const test = controller([], { save_search_node: () => { throw new Error("durable capacity"); } });
    await test.control.load();
    for (let index = 0; index < 100; index++) expect(test.control.add(node(`failed-${index}`))).toBe(true);
    await flush();
    expect(test.control.add(node("overflow"))).toBe(false);
    expect(test.state().nodes).toHaveLength(100);
    expect(test.state().nodes[0].id).toBe("failed-0");
    expect(test.state().error).toBeTruthy();
  });

  it("keeps a new local search while an older list loads and saves it after support is established", async () => {
    const held = deferred();
    const test = controller([], { list_search_nodes: () => held.promise });
    const loading = test.control.load(); test.control.add(node("new"));
    expect(test.calls("save_search_node")).toEqual([]);
    held.resolve(listing([descriptor("old")], "old")); await loading; await flush();
    expect(test.state().nodes.map((entry) => entry.id)).toEqual(["old", "new"]);
    expect(test.state().nodes.every((entry) => entry.durable)).toBe(true);
    expect(test.state().nodes[0].sessionId).toBe("");
  });

  it("keeps durable restore and refinement requests scoped despite live-session expiry", () => {
    const target = { ...node("child", "parent"), durable: true, sessionId: "", offset: 200 };
    expect(nodeSnapshotRequest(target)).toEqual({ tree_node_id: "child", offset: 200, limit: 200 });
    expect(nodeParentRequest(target)).toEqual({ within_tree_node_id: "child" });
    expect(() => nodeParentRequest({ ...target, durable: false })).toThrow();
  });

  it("renders hierarchy and wires rename, collapse, delete and active scope without search side effects", () => {
    const onUpdate = vi.fn(); const onDelete = vi.fn(); const onRestore = vi.fn(); const onRefresh = vi.fn();
    const state: SearchTreeState = { status: "supported", error: null, nodes: [node("root"), node("child", "root")] };
    const props = { state, activeId: "child", searching: false, onUpdate, onDelete, onRestore, onRefresh, onRetry: vi.fn(), onReload: vi.fn() };
    const view = render(<SearchTree {...props} />);
    expect(screen.getByRole("treeitem", { name: "搜索节点 child" })).toHaveAttribute("aria-selected", "true");
    fireEvent.click(screen.getByRole("button", { name: "重命名搜索 root" }));
    fireEvent.change(screen.getByRole("textbox", { name: "搜索节点名称 root" }), { target: { value: "  renamed  " } });
    fireEvent.keyDown(screen.getByRole("textbox", { name: "搜索节点名称 root" }), { key: "Enter" });
    expect(onUpdate).toHaveBeenCalledWith("root", { title: "renamed" });
    fireEvent.click(screen.getByRole("button", { name: "折叠搜索分支 root" }));
    expect(onUpdate).toHaveBeenCalledWith("root", { collapsed: true });
    view.rerender(<SearchTree {...props} state={{ ...state, nodes: [{ ...node("root"), collapsed: true }, node("child", "root")] }} />);
    expect(screen.queryByRole("treeitem", { name: "搜索节点 child" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "删除搜索分支 root" })); expect(onDelete).toHaveBeenCalledWith("root");
    expect(onRestore).not.toHaveBeenCalled(); expect(onRefresh).not.toHaveBeenCalled();
  });

  it.each(["draft", "search"])("late startup tree does not replace a newer %s", async (action) => {
    const held = deferred();
    const test = backend([descriptor("old")], { list_search_nodes: () => held.promise });
    render(<App api={test.api} />);
    const input = screen.getByRole("searchbox", { name: "搜索音效" });
    fireEvent.change(input, { target: { value: "new draft" } });
    if (action === "search") {
      fireEvent.submit(screen.getByRole("form", { name: "搜索控制" }));
      await waitFor(() => expect(test.calls("search")).toHaveLength(1));
    }
    await act(async () => { held.resolve(listing([descriptor("old")], "old")); await flush(); });
    expect(input).toHaveValue("new draft");
    expect(test.calls("search").filter((params) => params.tree_node_id)).toEqual([]);
    expect(test.calls("search")).toHaveLength(action === "search" ? 1 : 0);
  });

  it("App API replacement ignores the previous generation's active tree", async () => {
    const held = deferred();
    const previous = backend([], { list_search_nodes: () => held.promise });
    const next = backend([descriptor("current")]);
    const view = render(<App api={previous.api} />);
    view.rerender(<App api={next.api} />);
    await screen.findByRole("treeitem", { name: "搜索节点 current" });
    await act(async () => { held.resolve(listing([descriptor("obsolete")], "obsolete")); await flush(); });
    expect(screen.queryByRole("treeitem", { name: "搜索节点 obsolete" })).toBeNull();
    expect(previous.calls("search")).toEqual([]); expect(next.calls("search")).toEqual([]);
  });

  it("failed child restore and explicit refresh never widen to a root query", async () => {
    const test = backend([descriptor("root"), descriptor("child", "root")], { search: () => { throw new Error("stored snapshot unavailable"); } });
    render(<App api={test.api} />);
    expect(revealHistoryActions(await screen.findByRole("group", { name: "搜索操作 child" }))).toHaveFocus();
    fireEvent.click(await screen.findByRole("button", { name: "恢复搜索 child" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "搜索" })).toBeEnabled());
    fireEvent.click(screen.getByRole("button", { name: "重新执行搜索 child" }));
    await waitFor(() => expect(test.calls("search")).toHaveLength(2));
    expect(test.calls("search")[0]).toEqual({ tree_node_id: "child", limit: 200, offset: 0 });
    expect(test.calls("search")[1]).toMatchObject({ within_tree_node_id: "root" });
    expect(test.calls("save_search_node")).toEqual([]);
  });

  it("deleting an inactive ancestor discards its in-flight explicit child refresh", async () => {
    const held = deferred();
    const test = backend([descriptor("ancestor"), descriptor("child", "ancestor"), descriptor("other")]);
    test.handlers.search = (params) => params.tree_node_id ? test.defaults.search(params) : held.promise;
    render(<App api={test.api} />);
    expect(revealHistoryActions(await screen.findByRole("group", { name: "搜索操作 other" }))).toHaveFocus();
    fireEvent.click(await screen.findByRole("button", { name: "恢复搜索 other" }));
    await waitFor(() => expect(screen.getByRole("treeitem", { name: "搜索节点 other" })).toHaveAttribute("aria-selected", "true"));
    expect(revealHistoryActions(screen.getByRole("group", { name: "搜索操作 child" }))).toHaveFocus();
    fireEvent.click(screen.getByRole("button", { name: "重新执行搜索 child" }));
    await waitFor(() => expect(test.calls("search")).toHaveLength(2));
    expect(test.calls("search")[1]).toMatchObject({ within_tree_node_id: "ancestor" });
    expect(revealHistoryActions(screen.getByRole("group", { name: "搜索操作 ancestor" }))).toHaveFocus();
    fireEvent.click(screen.getByRole("button", { name: "删除搜索分支 ancestor" }));
    fireEvent.click(screen.getByRole("button", { name: "确认删除" }));
    await waitFor(() => expect(screen.queryByRole("treeitem", { name: "搜索节点 child" })).toBeNull());
    await act(async () => {
      held.resolve({ sessionId: "live-deleted-child", results: [{ id: 7, libraryId: "synthetic", path: "E:\\orphan.wav", fileName: "orphan.wav", extension: "wav", parentPath: "E:\\", sizeBytes: 1, score: 0.3 }], total: 1, hasMore: false, warning: null, elapsedMs: 1, totalIsExact: true });
      await flush();
    });
    expect(screen.queryByRole("button", { name: "选择 orphan.wav" })).toBeNull();
    expect(screen.getByRole("treeitem", { name: "搜索节点 other" })).toHaveAttribute("aria-selected", "true");
    expect(test.calls("save_search_node")).toEqual([]);
  });
});

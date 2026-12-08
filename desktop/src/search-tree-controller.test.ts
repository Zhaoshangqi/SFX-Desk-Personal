import { describe, expect, it, vi } from "vitest";
import { createSearchTreeController, type SearchTreeState } from "./search-tree-controller";
import { searchKey, type SearchNode } from "./search-model";
import type { DesktopApi } from "./lib/backend";

const options = { query: "executed", mode: "keyword", sort: "name", filters: {} };
const limits = { maxNodes: 32, maxRows: 2000000, maxBytes: 134217728 };
const node = (id: string, parentId: string | null = null): SearchNode => ({ id, parentId, options, key: searchKey(options, parentId), sessionId: `live-${id}`, offset: 0, total: 401, selectedId: null, scrollTop: 0 });
const saved = (id: string, parentId: string | null = null) => ({ ...node(id, parentId), title: id, collapsed: false, createdAt: "created", updatedAt: "updated" });
function deferred<Value>() {
  let resolve!: (value: Value) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<Value>((resolveValue, rejectValue) => { resolve = resolveValue; reject = rejectValue; });
  return { promise, resolve, reject };
}
const flush = async () => { for (let count = 0; count < 20; count++) await Promise.resolve(); };
function setup(override?: (method: string, params: Record<string, unknown>) => unknown) {
  let state: SearchTreeState = { nodes: [], status: "loading", error: null };
  const request = vi.fn(async (method: string, params: Record<string, unknown> = {}) => {
    const result = override?.(method, params);
    if (result !== undefined) return result;
    if (method === "list_search_nodes") return { version: 1, nodes: [], activeId: null, limits };
    if (method === "save_search_node") return saved(String(params.node_id), params.parent_id as string | null);
    if (method === "update_search_node") return saved(String(params.node_id));
    if (method === "delete_search_node") return { deletedIds: [params.node_id], activeId: null };
    return null;
  });
  const controller = createSearchTreeController(request as DesktopApi["request"], (value) => { state = value; });
  return { controller, request, state: () => state };
}

describe("search tree persistence controller", () => {
  it.each(["similarity-desc", "similarity-asc"])("accepts and restores library similarity acknowledgments: %s", async (sort) => {
    const descriptor = { ...saved("root"), options: { ...options, mode: "audio", sort, referenceId: 129097, filters: { libraryId: "fixture" } } };
    const test = setup((method) => method === "save_search_node" ? descriptor : undefined);
    await test.controller.load(); test.controller.add(node("root")); await flush();
    expect(test.state().nodes[0]).toMatchObject({ persistence: "saved", durable: true, options: descriptor.options });
    const reopened = setup((method) => method === "list_search_nodes" ? { version: 1, nodes: [descriptor], activeId: "root", limits } : undefined);
    await reopened.controller.load();
    expect(reopened.state()).toMatchObject({ status: "supported", loadedActiveId: "root", nodes: [{ options: descriptor.options }] });
  });
  it.each([{ libraryIds: [] }, { libraryIds: ["air", "boom"] }])("accepts and restores authoritative workspace ID arrays: %j", async ({ libraryIds }) => {
    const descriptor = { ...saved("root"), options: { ...options, filters: { libraryIds } } };
    const test = setup((method) => method === "save_search_node" ? descriptor : undefined);
    await test.controller.load(); test.controller.add(node("root")); await flush();
    expect(test.state().nodes[0]).toMatchObject({ persistence: "saved", durable: true, options: descriptor.options });
    const reopened = setup((method) => method === "list_search_nodes" ? { version: 1, nodes: [descriptor], activeId: "root", limits } : undefined);
    await reopened.controller.load();
    expect(reopened.state()).toMatchObject({ status: "supported", loadedActiveId: "root", nodes: [{ options: descriptor.options }] });
  });
  it.each([{ libraryIds: "air" }, { libraryIds: [1] }, { libraryIds: [""] }, { libraryIds: ["air", "air"] }, { ucs: ["AIR"] }])("rejects invalid workspace or other array filters: %j", async (filters) => {
    const test = setup((method) => method === "save_search_node" ? { ...saved("root"), options: { ...options, filters } } : undefined);
    await test.controller.load(); test.controller.add(node("root")); await flush();
    expect(test.state().nodes[0].persistence).toBe("failed");
  });
  it("serializes parent before child, preserving exact retry IDs after lost acknowledgments", async () => {
    let fail = true;
    const test = setup((method, params) => method === "save_search_node" && params.node_id === "parent" && fail ? Promise.reject(new Error("ack lost")) : undefined);
    await test.controller.load();
    test.controller.add(node("parent")); test.controller.add(node("child", "parent"));
    await flush();
    expect(test.state().nodes.map((entry) => entry.persistence)).toEqual(["failed", "retryable"]);
    expect(test.request.mock.calls.filter(([method]) => method === "save_search_node")).toHaveLength(1);
    fail = false; test.controller.retry("parent"); await flush();
    expect(test.state().nodes.map((entry) => entry.persistence)).toEqual(["saved", "saved"]);
    expect(test.request.mock.calls.filter(([method]) => method === "save_search_node").map(([, params]) => params)).toEqual([
      { node_id: "parent", session_id: "live-parent", parent_id: null }, { node_id: "parent", session_id: "live-parent", parent_id: null }, { node_id: "child", session_id: "live-child", parent_id: "parent" },
    ]);
  });
  it("requires a real acknowledgment, not null, malformed data, or a different ID", async () => {
    for (const acknowledgment of [null, {}, saved("different")]) {
      const test = setup((method) => method === "save_search_node" ? Promise.resolve(acknowledgment) : undefined);
      await test.controller.load(); test.controller.add(node("root")); await flush();
      expect(test.state().nodes[0]).toMatchObject({ persistence: "failed" });
      expect(test.state().nodes[0].durable).not.toBe(true);
    }
  });
  it("uses authoritative acknowledged options instead of trusting the frontend conditions", async () => {
    const test = setup((method) => method === "save_search_node" ? { ...saved("root"), options: { ...options, query: "authoritative executed" } } : undefined);
    await test.controller.load(); test.controller.add(node("root")); await flush();
    expect(test.state().nodes[0].options.query).toBe("authoritative executed");
    expect(test.request.mock.calls.find(([method]) => method === "save_search_node")?.[1]).toEqual({ node_id: "root", session_id: "live-root", parent_id: null });
  });
  it("retains all failed nodes and ancestors instead of evicting silently at durable capacity", async () => {
    const test = setup((method) => method === "save_search_node" ? Promise.reject(new Error("capacity")) : undefined);
    await test.controller.load();
    for (let index = 0; index < 35; index++) test.controller.add(node(`root-${index}`));
    await flush(); await flush();
    expect(test.state().nodes).toHaveLength(35);
    expect(test.state().nodes[0].id).toBe("root-0");
  });
  it("retries a failed load and drains the nodes accepted while storage was unavailable", async () => {
    let fail = true;
    const test = setup((method) => method === "list_search_nodes" && fail ? Promise.reject(new Error("disk")) : undefined);
    await test.controller.load(); test.controller.add(node("root"));
    fail = false; await test.controller.load(); await flush();
    expect(test.state().nodes[0].persistence).toBe("saved");
  });
  it("keeps newer view edits when an older update acknowledgment arrives and retries view state only", async () => {
    const pending = deferred<unknown>();
    let hold = true;
    const test = setup((method) => method === "update_search_node" && hold ? pending.promise : undefined);
    await test.controller.load(); test.controller.add(node("root")); await flush();
    test.controller.update("root", { title: "older", selected_id: 7 });
    test.controller.update("root", { title: "newer", selected_id: 8, scroll_top: 90 });
    hold = false; pending.resolve(saved("root")); await flush();
    expect(test.state().nodes[0]).toMatchObject({ title: "newer", selectedId: 8, scrollTop: 90, persistence: "saved" });
    expect(test.request.mock.calls.filter(([method]) => method === "update_search_node").at(-1)?.[1]).toMatchObject({ title: "newer", selected_id: 8, scroll_top: 90 });
  });
  it("does not persist an accepted child after its parent was deleted while search was running", async () => {
    const test = setup(); await test.controller.load();
    test.controller.add(node("root")); await flush(); await test.controller.remove("root");
    expect(test.controller.add(node("late-child", "root"))).toBe(false);
    expect(test.state().nodes).toHaveLength(0);
  });
  it("does not infer live sessions from loaded descriptors even if a test double includes a session", async () => {
    const test = setup((method) => method === "list_search_nodes" ? { version: 1, nodes: [saved("root")], activeId: "root", limits } : undefined);
    await test.controller.load();
    expect(test.state().nodes[0]).toMatchObject({ durable: true, sessionId: "", persistence: "saved" });
  });
  it("surfaces invalid graphs and real RPC errors instead of silently treating them as temporary", async () => {
    for (const value of [Promise.reject(new Error("permission denied")), { version: 1, nodes: [saved("root", "missing")], activeId: null, limits: {} }, { version: 2, nodes: [], activeId: null, limits: {} }]) {
      const test = setup((method) => method === "list_search_nodes" ? value : undefined);
      await test.controller.load();
      expect(test.state().status).toBe("failed"); expect(test.state().error).toBeTruthy();
    }
  });
  it("bounds unsaved nodes without evicting failed snapshots and rejects further admission visibly", async () => {
    const test = setup((method) => method === "save_search_node" ? Promise.reject(new Error("capacity full")) : undefined);
    await test.controller.load();
    for (let index = 0; index < 100; index++) expect(test.controller.add(node(`root-${index}`))).toBe(true);
    expect(test.controller.add(node("overflow"))).toBe(false);
    expect(test.state().nodes).toHaveLength(100);
    expect(test.state().nodes[0].id).toBe("root-0");
    expect(test.state().error).toMatch(/容量|上限/);
    await flush();
    test.controller.dispose();
  });
  it("deleting a saved parent removes unsaved descendants after commit even if the server never saw them", async () => {
    const parentUpdate = deferred<unknown>();
    const test = setup((method) => method === "update_search_node" ? parentUpdate.promise : undefined);
    await test.controller.load(); test.controller.add(node("root")); await flush();
    test.controller.update("root", { active: true });
    test.controller.add(node("child", "root"));
    const deletion = test.controller.remove("root");
    parentUpdate.resolve(saved("root"));
    expect((await deletion)?.deletedIds).toContain("child");
    expect(test.state().nodes).toHaveLength(0);
  });
  it.each(["save_search_node", "update_search_node", "delete_search_node"])("never publishes late %s receipts after dispose", async (heldMethod) => {
    const pending = deferred<unknown>();
    const test = setup((method) => method === heldMethod ? pending.promise : undefined);
    await test.controller.load(); test.controller.add(node("root")); await flush();
    if (heldMethod === "update_search_node") test.controller.update("root", { title: "pending" });
    if (heldMethod === "delete_search_node") void test.controller.remove("root");
    test.controller.dispose();
    const before = test.state();
    pending.resolve(heldMethod === "delete_search_node" ? { deletedIds: ["root"], activeId: null } : saved("root")); await flush();
    expect(test.state()).toBe(before);
  });
  it("reserves bounded admission for simultaneous batch and foreground requests and releases cancelled slots", async () => {
    const test = setup(); await test.controller.load();
    const batch = test.controller.reserve(100)!;
    expect(test.controller.reserve()).toBeNull();
    batch.consume(); test.controller.add(node("accepted"));
    expect(test.controller.reserve()).toBeNull();
    batch.release();
    expect(test.controller.reserve()).not.toBeNull();
    await flush();
  });
  it("reconciles absence before removing a failed attempted save whose delete was not acknowledged", async () => {
    const test = setup((method) => ["save_search_node", "delete_search_node"].includes(method) ? Promise.reject(new Error("lost reply")) : undefined);
    await test.controller.load(); test.controller.add(node("root")); await flush();
    expect((await test.controller.remove("root"))?.deletedIds).toEqual(["root"]);
    expect(test.request.mock.calls.map(([method]) => method)).toEqual(["list_search_nodes", "save_search_node", "delete_search_node", "list_search_nodes"]);
    expect(test.state().nodes).toHaveLength(0);
  });
  it("retains a failed deletion if readback cannot prove the possibly committed node is absent", async () => {
    let committed = false;
    const test = setup((method) => {
      if (method === "save_search_node") { committed = true; return Promise.reject(new Error("lost save receipt")); }
      if (method === "delete_search_node") return Promise.reject(new Error("disk read only"));
      if (method === "list_search_nodes" && committed) return { version: 1, nodes: [saved("root")], activeId: null, limits };
    });
    await test.controller.load(); test.controller.add(node("root")); await flush();
    expect(await test.controller.remove("root")).toBeNull();
    expect(test.state().nodes).toHaveLength(1);
    expect(test.state().error).toMatch(/删除.*disk read only/);
  });
});

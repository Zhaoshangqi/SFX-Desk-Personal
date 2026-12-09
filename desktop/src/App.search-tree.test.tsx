import { historyAction, revealHistoryActions } from "./test/history-actions";
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { renderWithHistory as render } from "./test/render-with-history";
import { describe, expect, it, vi } from "vitest";
import App from "./App";
import type { DesktopApi } from "./lib/backend";
import { emptyOrganization, type SearchOptions } from "./organization-model";

const options: SearchOptions = { query: "door", mode: "hybrid", sort: "relevance", filters: {} };
const descriptor = (id = "root", parentId: string | null = null) => ({ id, parentId, options: { ...options, query: id }, title: id, collapsed: false, offset: 0, total: 401, selectedId: null as number | null, scrollTop: 0, createdAt: "2026-09-08T00:00:00Z", updatedAt: "2026-09-08T00:00:00Z" });
const listing = (nodes = [descriptor()], activeId: string | null = null) => ({ version: 1, nodes, activeId, limits: { maxNodes: 32, maxRows: 2000000, maxBytes: 134217728 } });
const file = { id: 7, libraryId: "library", path: "E:\\synthetic.wav", fileName: "synthetic.wav", extension: "wav", parentPath: "E:\\", sizeBytes: 10, score: .3 };
const response = (sessionId = "live") => ({ sessionId, results: [file], total: 401, hasMore: true, warning: null, elapsedMs: 1, totalIsExact: true });
function deferred<Value>() {
  let resolve!: (value: Value) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<Value>((resolveValue, rejectValue) => { resolve = resolveValue; reject = rejectValue; });
  return { promise, resolve, reject };
}
function harness(tree: unknown = listing(), intercept?: (method: string, params: Record<string, unknown>) => unknown) {
  let serial = 0;
  const sessions = new Map<string, SearchOptions>();
  const nodes = new Map<string, ReturnType<typeof descriptor>>();
  if (tree && typeof tree === "object" && "nodes" in tree) for (const node of (tree as ReturnType<typeof listing>).nodes) nodes.set(node.id, node);
  const request = vi.fn(async (method: string, params: Record<string, unknown> = {}) => {
    const override = intercept?.(method, params);
    if (override !== undefined) return override;
    if (method === "list_workspaces") return { workspaces: [], activeId: null };
    if (method === "search_result_facets") return null;
    if (method === "list_search_nodes") return tree;
    if (method === "organization") return emptyOrganization;
    if (method === "jobs") return [];
    if (method === "facets") return { categories: [], history: [] };
    if (method === "health") return { files: 0, vectors: 0, freeBytes: 0 };
    if (method === "preview") return null;
    if (method === "search") {
      const sessionId = `session-${++serial}`;
      sessions.set(sessionId, { ...options, query: String(params.query ?? ""), mode: String(params.mode ?? "hybrid") });
      return response(sessionId);
    }
    if (method === "save_search_node") {
      const node = { ...descriptor(String(params.node_id), params.parent_id as string | null), options: sessions.get(String(params.session_id))! };
      node.title = node.options.query || "全部素材";
      nodes.set(node.id, node);
      return node;
    }
    if (method === "update_search_node") {
      const node = { ...nodes.get(String(params.node_id))! };
      for (const field of ["title", "collapsed", "offset"] as const) if (field in params) Object.assign(node, { [field]: params[field] });
      if ("selected_id" in params) node.selectedId = params.selected_id as number | null;
      if ("scroll_top" in params) node.scrollTop = params.scroll_top as number;
      nodes.set(node.id, node);
      return node;
    }
    if (method === "delete_search_node") return { deletedIds: [params.node_id, "child", "grandchild"], activeId: null };
    return null;
  });
  const api = { request, listLibraries: vi.fn().mockResolvedValue([]), inspectSoundSeekerIndex: async () => ({ detected: false, libraries: [] }), toAssetUrl: (path: string) => path } as unknown as DesktopApi;
  const calls = (method: string) => request.mock.calls.filter(([name]) => name === method).map(([, params]) => params!);
  return { api, request, calls, nodes };
}
async function search(query: string, refine = false) {
  fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: query } });
  if (refine) fireEvent.click(screen.getByRole("button", { name: "应用筛选 / 结果内搜索" }));
  else fireEvent.submit(screen.getByRole("form", { name: "搜索控制" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "搜索" })).toBeEnabled());
}

describe("durable search tree workflow", () => {
  it("restores the pinned reference of an all-library similarity search", async () => {
    const saved = { ...descriptor("similar"), options: { ...options, query: "", mode: "audio", sort: "similarity-desc", referenceId: file.id, filters: {} } };
    const hit = { ...file, id: 8, libraryId: "other", fileName: "other.wav", semanticScore: .9 };
    const backend = harness(listing([saved]), (method, params) => {
      if (method === "detail" && params.file_id === file.id) return file;
      if (method === "search" && params.tree_node_id === "similar") return { ...response(), results: [hit] };
    });
    render(<App api={backend.api} />);
    revealHistoryActions(await screen.findByRole("group", { name: "搜索操作 similar" }));
    fireEvent.click(await screen.findByRole("button", { name: "恢复搜索 similar" }));
    expect(await screen.findByRole("button", { name: "选择 other.wav" })).toBeVisible();
    expect(await screen.findByRole("button", { name: "试听参考 synthetic.wav" })).toBeVisible();
    expect(screen.getByRole("region", { name: "当前生效条件" })).toHaveTextContent("全部素材库");
  });

  it("lists restart nodes without inference and restores by durable ID without requiring a response descriptor", async () => {
    const backend = harness();
    render(<App api={backend.api} />);
    expect(revealHistoryActions(await screen.findByRole("group", { name: "搜索操作 root" }))).toHaveFocus();
    const restore = await screen.findByRole("button", { name: "恢复搜索 root" });
    expect(backend.calls("search")).toHaveLength(0);
    fireEvent.click(restore);
    await screen.findByRole("button", { name: "选择 synthetic.wav" });
    expect(backend.calls("search")).toEqual([{ tree_node_id: "root", limit: 200, offset: 0 }]);
    expect(backend.calls("save_search_node")).toHaveLength(0);
  });
  it("displays accepted results before save acknowledgment and retries persistence without searching again", async () => {
    const save = deferred<unknown>();
    let fail = true;
    const backend = harness(listing([]), (method) => method === "save_search_node" && fail ? save.promise : undefined);
    render(<App api={backend.api} />);
    await search("door");
    expect(screen.getByRole("button", { name: "选择 synthetic.wav" })).toBeVisible();
    await waitFor(() => expect(backend.calls("save_search_node")).toHaveLength(1));
    expect(screen.getByLabelText("搜索节点保存状态 door")).toHaveTextContent("保存中");
    await act(async () => save.reject(new Error("disk full")));
    expect(screen.getByLabelText("搜索节点保存状态 door")).not.toHaveTextContent("已保存");
    fail = false;
    fireEvent.click(screen.getByRole("button", { name: "重试保存搜索 door" }));
    await waitFor(() => expect(screen.getByLabelText("搜索节点保存状态 door")).toHaveTextContent("已保存"));
    expect(backend.calls("search")).toHaveLength(1);
    expect(backend.calls("save_search_node")[1]).toEqual(backend.calls("save_search_node")[0]);
  });
  it("restores the active page, selection and scroll without letting initial library browse overwrite it", async () => {
    const root = { ...descriptor(), offset: 200, selectedId: 7, scrollTop: 87 };
    const backend = harness(listing([root], "root"));
    vi.mocked(backend.api.listLibraries).mockResolvedValue([{ id: "library", name: "Synthetic", rootPath: "E:\\", fileCount: 1, failedCount: 0, status: "ready" }]);
    render(<App api={backend.api} />);
    await waitFor(() => expect(screen.getByRole("button", { name: "选择 synthetic.wav" })).toHaveClass("result-row--selected"));
    expect(backend.calls("search")).toEqual([{ tree_node_id: "root", limit: 200, offset: 200 }]);
    await waitFor(() => expect(screen.getByRole("region", { name: "搜索结果" }).querySelector(".result-table")?.scrollTop).toBe(87));
  });
  it("keeps hierarchy and deletes descendants only after acknowledgment", async () => {
    const deletion = deferred<unknown>();
    const backend = harness(listing([descriptor(), descriptor("child", "root"), descriptor("grandchild", "child")]), (method) => method === "delete_search_node" ? deletion.promise : undefined);
    render(<App api={backend.api} />);
    await screen.findByRole("button", { name: "切换搜索 grandchild" });
    const root = screen.getByRole("treeitem", { name: "搜索节点 root" });
    expect(within(root).getByRole("treeitem", { name: "搜索节点 child" })).toBeVisible();
    expect(revealHistoryActions(screen.getByRole("group", { name: "搜索操作 root" }))).toHaveFocus();
    fireEvent.click(historyAction("删除搜索分支 root"));
    fireEvent.click(screen.getByRole("button", { name: "确认删除" }));
    expect(screen.getByRole("button", { name: "切换搜索 grandchild" })).toBeInTheDocument();
    await act(async () => deletion.resolve({ deletedIds: ["root", "child", "grandchild"], activeId: null }));
    expect(screen.queryByRole("button", { name: "切换搜索 grandchild" })).not.toBeInTheDocument();
  });

  it("persists rename, collapse and live selection/page/scroll without another search", async () => {
    const backend = harness(listing([descriptor(), descriptor("child", "root")]));
    render(<App api={backend.api} />);
    expect(revealHistoryActions(await screen.findByRole("group", { name: "搜索操作 root" }))).toHaveFocus();
    fireEvent.click(await screen.findByRole("button", { name: "恢复搜索 root" }));
    await screen.findByRole("button", { name: "选择 synthetic.wav" });
    fireEvent.click(screen.getByRole("button", { name: "选择 synthetic.wav" }));
    const table = screen.getByRole("region", { name: "搜索结果" }).querySelector(".result-table")!;
    fireEvent.scroll(table, { target: { scrollTop: 129 } });
    await waitFor(() => expect(backend.nodes.get("root")).toMatchObject({ selectedId: 7, scrollTop: 129 }));
    fireEvent.click(screen.getByRole("button", { name: "下一页" }));
    await waitFor(() => expect(backend.nodes.get("root")).toMatchObject({ offset: 200, selectedId: null, scrollTop: 0 }));
    expect(backend.calls("save_search_node")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "折叠搜索分支 root" }));
    expect(screen.queryByRole("button", { name: "切换搜索 child" })).not.toBeInTheDocument();
    expect(revealHistoryActions(screen.getByRole("group", { name: "搜索操作 root" }))).toHaveFocus();
    fireEvent.click(historyAction("重命名搜索 root"));
    fireEvent.change(screen.getByLabelText("搜索节点名称 root"), { target: { value: "Door collection" } });
    fireEvent.click(screen.getByRole("button", { name: "确认名称" }));
    await waitFor(() => expect(backend.nodes.get("root")).toMatchObject({ title: "Door collection", collapsed: true }));
    expect(backend.calls("search")).toEqual([{ tree_node_id: "root", offset: 0, limit: 200 }, { session_id: "session-1", offset: 200, limit: 200 }]);
  });

  it("never widens a persisted child refresh after exact restore fails", async () => {
    const backend = harness(listing([descriptor(), descriptor("child", "root")]), (method, params) => {
      if (method === "search" && (params.tree_node_id || params.within_tree_node_id)) return Promise.reject(new Error("catalog member changed"));
    });
    render(<App api={backend.api} />);
    expect(revealHistoryActions(await screen.findByRole("group", { name: "搜索操作 child" }))).toHaveFocus();
    fireEvent.click(await screen.findByRole("button", { name: "恢复搜索 child" }));
    await screen.findByText("Error: catalog member changed");
    fireEvent.click(historyAction("重新执行搜索 child"));
    await waitFor(() => expect(backend.calls("search")).toHaveLength(2));
    expect(backend.calls("search")[1]).toMatchObject({ query: "child", within_tree_node_id: "root" });
    expect(backend.calls("search")[1]).not.toHaveProperty("within_session");
    expect(backend.calls("save_search_node")).toHaveLength(0);
  });

  it("late startup loading lists nodes and browses the catalog without restoring over a new draft", async () => {
    const pending = deferred<unknown>();
    const backend = harness(listing(), (method) => method === "list_search_nodes" ? pending.promise : undefined);
    vi.mocked(backend.api.listLibraries).mockResolvedValue([{ id: "library", name: "Synthetic", rootPath: "E:\\", fileCount: 1, failedCount: 0, status: "ready" }]);
    render(<App api={backend.api} />);
    fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: "new draft" } });
    await act(async () => pending.resolve(listing([descriptor()], "root")));
    expect(screen.getByRole("searchbox", { name: "搜索音效" })).toHaveValue("new draft");
    expect(backend.calls("search")).toEqual([{ query: "" }]);
    expect(screen.getByRole("button", { name: "切换搜索 root" })).toBeInTheDocument();
  });

  it("late startup loading merges accepted new nodes without restoring over a newer search", async () => {
    const pending = deferred<unknown>();
    const backend = harness(listing(), (method) => method === "list_search_nodes" ? pending.promise : undefined);
    render(<App api={backend.api} />);
    await search("new search");
    expect(backend.calls("save_search_node")).toHaveLength(0);
    await act(async () => pending.resolve(listing([descriptor()], "root")));
    await waitFor(() => expect(backend.calls("save_search_node")).toHaveLength(1));
    expect(backend.calls("search")).toHaveLength(1);
    expect(screen.getByRole("button", { name: "切换搜索 new search" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("button", { name: "切换搜索 root" })).toBeVisible();
  });

  it("ignores a late restore after a newer search and saves only the accepted nonpage node", async () => {
    const restore = deferred<unknown>();
    const backend = harness(listing(), (method, params) => method === "search" && params.tree_node_id ? restore.promise : undefined);
    render(<App api={backend.api} />);
    expect(revealHistoryActions(await screen.findByRole("group", { name: "搜索操作 root" }))).toHaveFocus();
    fireEvent.click(await screen.findByRole("button", { name: "恢复搜索 root" }));
    await search("newer");
    await act(async () => restore.resolve(response("old-restoration")));
    expect(screen.getByRole("searchbox", { name: "搜索音效" })).toHaveValue("newer");
    expect(screen.getByRole("button", { name: "切换搜索 newer" })).toHaveAttribute("aria-current", "page");
    expect(backend.calls("save_search_node")).toHaveLength(1);
  });

  it("queues batch children after parent save acknowledgment without stealing foreground focus", async () => {
    const savedParent = deferred<unknown>();
    let hold = true;
    const backend = harness(listing([]), (method) => method === "save_search_node" && hold ? savedParent.promise : undefined);
    render(<App api={backend.api} />);
    await search("door");
    const parent = backend.calls("save_search_node")[0];
    fireEvent.click(screen.getByLabelText("在当前全部结果内搜索"));
    fireEvent.click(screen.getByRole("button", { name: "批量搜索" }));
    fireEvent.change(screen.getByLabelText("批量查询内容"), { target: { value: "metal\nwood" } });
    fireEvent.click(screen.getByRole("button", { name: "执行批量" }));
    fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
    await screen.findByRole("button", { name: "切换搜索 wood" });
    expect(backend.calls("save_search_node")).toHaveLength(1);
    hold = false;
    const acknowledged = { ...descriptor(String(parent.node_id)), options, title: "door" };
    backend.nodes.set(acknowledged.id, acknowledged);
    await act(async () => savedParent.resolve(acknowledged));
    await waitFor(() => expect(backend.calls("save_search_node")).toHaveLength(3));
    expect(backend.calls("save_search_node").slice(1).every((params) => params.parent_id === parent.node_id)).toBe(true);
    expect(backend.calls("save_search_node").every((params) => Object.keys(params).sort().join() === "node_id,parent_id,session_id")).toBe(true);
    expect(screen.getByRole("button", { name: "切换搜索 door" })).toHaveAttribute("aria-current", "page");
    expect(backend.calls("update_search_node").filter((params) => params.active).every((params) => params.node_id === parent.node_id)).toBe(true);
  });

  it("keeps null-list legacy temporary flow, while real list errors remain visible and retryable", async () => {
    const legacy = harness(null);
    const view = render(<App api={legacy.api} />);
    await search("legacy");
    expect(screen.getByLabelText("搜索节点保存状态 legacy")).toHaveTextContent("临时");
    expect(legacy.calls("save_search_node")).toHaveLength(0);
    view.unmount();
    let fail = true;
    const backend = harness(listing([]), (method) => method === "list_search_nodes" && fail ? Promise.reject(new Error("corrupt store")) : undefined);
    render(<App api={backend.api} />);
    await screen.findByText(/搜索树加载失败.*corrupt store/);
    await search("new");
    fail = false;
    fireEvent.click(screen.getByRole("button", { name: "重试加载搜索树" }));
    await waitFor(() => expect(backend.calls("save_search_node")).toHaveLength(1));
  });

  it("invalidates loaded sessions and ignores old API save/load callbacks on reconnect", async () => {
    const save = deferred<unknown>();
    const old = harness(listing([]), (method) => method === "save_search_node" ? save.promise : undefined);
    const view = render(<App api={old.api} />);
    await search("old");
    const oldParams = old.calls("save_search_node")[0];
    const replacement = harness(listing([descriptor("replacement")], "replacement"));
    view.rerender(<App api={replacement.api} />);
    await waitFor(() => expect(replacement.calls("search")).toHaveLength(1));
    await act(async () => save.resolve({ ...descriptor(String(oldParams.node_id)), title: "old" }));
    expect(screen.queryByRole("button", { name: "切换搜索 old" })).not.toBeInTheDocument();
    expect(replacement.calls("search")).toEqual([{ tree_node_id: "replacement", offset: 0, limit: 200 }]);
    expect(replacement.calls("save_search_node")).toHaveLength(0);
  });
  it("does not reuse a previous API's live session while reconnect loading is pending", async () => {
    const old = harness(null);
    const view = render(<App api={old.api} />);
    await search("old");
    fireEvent.click(screen.getByLabelText("在当前全部结果内搜索"));
    const pending = deferred<unknown>();
    const replacement = harness(null, (method) => method === "list_search_nodes" ? pending.promise : undefined);
    view.rerender(<App api={replacement.api} />);
    await search("new", true);
    expect(replacement.calls("search")).toHaveLength(0);
    await act(async () => pending.resolve(null));
  });
  it("honors the acknowledged active fallback after deleting the currently viewed child", async () => {
    const backend = harness(listing([descriptor(), descriptor("child", "root")], "child"), (method) => method === "delete_search_node" ? { deletedIds: ["child"], activeId: "root" } : undefined);
    render(<App api={backend.api} />);
    await waitFor(() => expect(screen.getByRole("button", { name: "切换搜索 child" })).toHaveAttribute("aria-current", "page"));
    expect(revealHistoryActions(screen.getByRole("group", { name: "搜索操作 child" }))).toHaveFocus();
    fireEvent.click(historyAction("删除搜索分支 child"));
    await waitFor(() => expect(screen.getByRole("button", { name: "切换搜索 root" })).toHaveAttribute("aria-current", "page"));
    expect(backend.calls("search").at(-1)).toEqual({ tree_node_id: "root", offset: 0, limit: 200 });
  });
  it.each([null, ["library"], []].map((libraryIds) => ({ libraryIds })))("returns to catalog browsing after the last history deletion with workspace libraries $libraryIds", async ({ libraryIds }) => {
    const filters: SearchOptions["filters"] = libraryIds === null ? {} : { libraryIds };
    const root = { ...descriptor(), options: { ...options, filters } };
    const catalog = libraryIds?.length === 0 ? [] : [{ ...file, id: 8, fileName: "catalog.wav" }];
    const backend = harness(listing([root], "root"), (method, params) => {
      if (method === "list_workspaces") return libraryIds === null ? { activeId: null, workspaces: [] } : { activeId: "group", workspaces: [{ id: "group", name: "Group", libraryIds }] };
      if (method === "search" && !params.tree_node_id) return { ...response("catalog"), results: catalog, total: catalog.length, hasMore: false };
      return undefined;
    });
    vi.mocked(backend.api.listLibraries).mockResolvedValue([{ id: "library", name: "Synthetic", rootPath: "E:\\", fileCount: 1, failedCount: 0, status: "ready" }]);
    render(<App api={backend.api} />);
    await screen.findByRole("button", { name: "选择 synthetic.wav" });
    fireEvent.click(historyAction("删除搜索分支 root"));
    await waitFor(() => expect(backend.calls("search")).toHaveLength(2));
    expect(backend.calls("search")[1]).toEqual({ query: "", mode: "keyword", sort: "name", filters, limit: 200, offset: 0 });
    await waitFor(() => expect(screen.getByRole("button", { name: "搜索" })).toBeEnabled());
    expect(screen.queryByRole("button", { name: "选择 synthetic.wav" })).not.toBeInTheDocument();
    if (catalog.length) expect(screen.getByRole("button", { name: "选择 catalog.wav" })).toBeVisible();
    else expect(screen.getByText("没有匹配的素材")).toBeVisible();
    expect(screen.queryAllByRole("treeitem", { name: /^搜索节点 / })).toHaveLength(0);
    expect(backend.calls("save_search_node")).toHaveLength(0);
    expect(screen.getByRole("searchbox", { name: "搜索音效" })).toHaveValue("");
  });
  it("does not replace a later draft when the last history deletion finishes", async () => {
    const deletion = deferred<unknown>();
    const backend = harness(listing([descriptor()], "root"), (method) => method === "delete_search_node" ? deletion.promise : undefined);
    render(<App api={backend.api} />);
    await screen.findByRole("button", { name: "选择 synthetic.wav" });
    fireEvent.click(historyAction("删除搜索分支 root"));
    fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: "later draft" } });
    await act(async () => deletion.resolve({ deletedIds: ["root"], activeId: null }));
    expect(screen.getByRole("searchbox", { name: "搜索音效" })).toHaveValue("later draft");
    expect(backend.calls("search")).toHaveLength(1);
  });
  it("returns to the catalog when the last history is deleted while its startup restore is pending", async () => {
    const restore = deferred<unknown>();
    const backend = harness(listing([descriptor()], "root"), (method, params) => {
      if (method === "search" && params.tree_node_id) return restore.promise;
      if (method === "search") return { ...response("catalog"), results: [{ ...file, id: 8, fileName: "catalog.wav" }] };
      return undefined;
    });
    render(<App api={backend.api} />);
    await waitFor(() => expect(backend.calls("search")).toHaveLength(1));
    fireEvent.click(historyAction("删除搜索分支 root"));
    await screen.findByRole("button", { name: "选择 catalog.wav" });
    await act(async () => restore.resolve(response("deleted")));
    expect(screen.getByRole("button", { name: "选择 catalog.wav" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "选择 synthetic.wav" })).not.toBeInTheDocument();
    expect(screen.queryAllByRole("treeitem", { name: /^搜索节点 / })).toHaveLength(0);
    expect(backend.calls("save_search_node")).toHaveLength(0);
  });
  it("browses the first added library even when startup had no libraries or history", async () => {
    const backend = harness(listing([]));
    backend.api.chooseLibrary = async () => "E:\\synthetic";
    vi.mocked(backend.api.listLibraries).mockResolvedValueOnce([]).mockResolvedValue([{ id: "library", name: "Synthetic", rootPath: "E:\\synthetic", fileCount: 1, failedCount: 0, status: "ready" }]);
    render(<App api={backend.api} />);
    await waitFor(() => expect(backend.calls("facets")).toHaveLength(1));
    expect(backend.calls("search")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "添加素材库" }));
    await screen.findByRole("button", { name: "选择 synthetic.wav" });
    expect(backend.calls("search")).toEqual([{ query: "" }]);
  });
  it("preserves query edit ownership even when changed away and back during a saved restore", async () => {
    const pending = deferred<unknown>();
    const backend = harness(listing(), (method, params) => method === "search" && params.tree_node_id ? pending.promise : undefined);
    render(<App api={backend.api} />);
    await search("wind");
    expect(revealHistoryActions(screen.getByRole("group", { name: "搜索操作 root" }))).toHaveFocus();
    fireEvent.click(historyAction("恢复搜索 root"));
    fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: "changed" } });
    fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: "wind" } });
    await act(async () => pending.resolve(response()));
    expect(screen.getByRole("searchbox", { name: "搜索音效" })).toHaveValue("wind");
  });
  it("keeps selection and scroll changes made to the visible node during another node restore", async () => {
    const pending = deferred<unknown>();
    const backend = harness(listing([descriptor(), descriptor("other")]), (method, params) => method === "search" && params.tree_node_id === "other" ? pending.promise : undefined);
    render(<App api={backend.api} />);
    expect(revealHistoryActions(await screen.findByRole("group", { name: "搜索操作 root" }))).toHaveFocus();
    fireEvent.click(await screen.findByRole("button", { name: "恢复搜索 root" }));
    await screen.findByRole("button", { name: "选择 synthetic.wav" });
    expect(revealHistoryActions(screen.getByRole("group", { name: "搜索操作 other" }))).toHaveFocus();
    fireEvent.click(historyAction("恢复搜索 other"));
    fireEvent.click(screen.getByRole("button", { name: "选择 synthetic.wav" }));
    fireEvent.scroll(screen.getByRole("region", { name: "搜索结果" }).querySelector(".result-table")!, { target: { scrollTop: 99 } });
    await waitFor(() => expect(backend.nodes.get("root")).toMatchObject({ selectedId: 7, scrollTop: 99 }));
    await act(async () => pending.resolve(response()));
  });
  it("does not silently downgrade actual unknown-method RPC errors", async () => {
    const backend = harness(null, (method) => method === "list_search_nodes" ? Promise.reject({ code: "unknown_method", message: "RPC mismatch" }) : undefined);
    render(<App api={backend.api} />);
    expect(await screen.findByRole("button", { name: "重试加载搜索树" })).toBeVisible();
  });
  it("cancels the remaining batch when its frozen parent is deleted after foreground navigation", async () => {
    const held = deferred<unknown>();
    const backend = harness(listing([descriptor(), descriptor("other")]), (method, params) => method === "search" && params.query === "metal" ? held.promise : undefined);
    render(<App api={backend.api} />);
    expect(revealHistoryActions(await screen.findByRole("group", { name: "搜索操作 root" }))).toHaveFocus();
    fireEvent.click(await screen.findByRole("button", { name: "恢复搜索 root" }));
    await screen.findByRole("button", { name: "选择 synthetic.wav" });
    fireEvent.click(screen.getByLabelText("在当前全部结果内搜索"));
    fireEvent.click(screen.getByRole("button", { name: "批量搜索" }));
    fireEvent.change(screen.getByLabelText("批量查询内容"), { target: { value: "metal\nwood" } });
    fireEvent.click(screen.getByRole("button", { name: "执行批量" }));
    await waitFor(() => expect(backend.calls("search").at(-1)?.query).toBe("metal"));
    fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
    expect(revealHistoryActions(screen.getByRole("group", { name: "搜索操作 other" }))).toHaveFocus();
    fireEvent.click(historyAction("恢复搜索 other"));
    await waitFor(() => expect(screen.getByRole("button", { name: "切换搜索 other" })).toHaveAttribute("aria-current", "page"));
    expect(revealHistoryActions(screen.getByRole("group", { name: "搜索操作 root" }))).toHaveFocus();
    fireEvent.click(historyAction("删除搜索分支 root"));
    await waitFor(() => expect(screen.queryByRole("button", { name: "切换搜索 root" })).not.toBeInTheDocument());
    await act(async () => held.resolve(response("orphan-batch")));
    expect(backend.calls("search").filter((params) => params.query === "wood")).toHaveLength(0);
    expect(backend.calls("save_search_node")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "批量搜索" }));
    expect(screen.getByText("metal · 已停止（结果不保留）")).toBeVisible();
  });
  it("a late deletion receipt cannot cancel an unrelated newer foreground search", async () => {
    const deletion = deferred<unknown>();
    const newer = deferred<unknown>();
    const backend = harness(listing(), (method, params) => method === "delete_search_node" ? deletion.promise : method === "search" && params.query === "newer" ? newer.promise : undefined);
    render(<App api={backend.api} />);
    expect(revealHistoryActions(await screen.findByRole("group", { name: "搜索操作 root" }))).toHaveFocus();
    fireEvent.click(await screen.findByRole("button", { name: "恢复搜索 root" }));
    await screen.findByRole("button", { name: "选择 synthetic.wav" });
    expect(revealHistoryActions(screen.getByRole("group", { name: "搜索操作 root" }))).toHaveFocus();
    fireEvent.click(historyAction("删除搜索分支 root"));
    fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: "newer" } });
    fireEvent.submit(screen.getByRole("form", { name: "搜索控制" }));
    await act(async () => deletion.resolve({ deletedIds: ["root"], activeId: null }));
    await act(async () => newer.resolve(response("newer-session")));
    expect(screen.getByRole("button", { name: "选择 synthetic.wav" })).toBeVisible();
    expect(screen.getByRole("button", { name: "切换搜索 newer" })).toHaveAttribute("aria-current", "page");
  });
  it("shows startup browsing independently of a blocked tree list and saves it only after an empty tree arrives", async () => {
    const pending = deferred<unknown>();
    const backend = harness(listing([]), (method) => method === "list_search_nodes" ? pending.promise : undefined);
    vi.mocked(backend.api.listLibraries).mockResolvedValue([{ id: "library", name: "Synthetic", rootPath: "E:\\", fileCount: 1, failedCount: 0, status: "ready" }]);
    render(<App api={backend.api} />);
    await screen.findByRole("button", { name: "选择 synthetic.wav" });
    expect(backend.calls("search")).toEqual([{ query: "" }]);
    expect(backend.calls("save_search_node")).toHaveLength(0);
    expect(screen.queryByRole("button", { name: "切换搜索 全部素材" })).not.toBeInTheDocument();
    await act(async () => pending.resolve(listing([])));
    await waitFor(() => expect(backend.calls("save_search_node")).toHaveLength(1));
    expect(backend.calls("search")).toHaveLength(1);
  });
  it("replaces only the provisional browse when a slow list restores old active state, without saving the anonymous browse", async () => {
    const pending = deferred<unknown>();
    const backend = harness(listing(), (method) => method === "list_search_nodes" ? pending.promise : undefined);
    vi.mocked(backend.api.listLibraries).mockResolvedValue([{ id: "library", name: "Synthetic", rootPath: "E:\\", fileCount: 1, failedCount: 0, status: "ready" }]);
    render(<App api={backend.api} />);
    await screen.findByRole("button", { name: "选择 synthetic.wav" });
    await act(async () => pending.resolve(listing([descriptor()], "root")));
    await waitFor(() => expect(screen.getByRole("button", { name: "切换搜索 root" })).toHaveAttribute("aria-current", "page"));
    expect(backend.calls("search")).toEqual([{ query: "" }, { tree_node_id: "root", limit: 200, offset: 0 }]);
    expect(backend.calls("save_search_node")).toHaveLength(0);
  });
});

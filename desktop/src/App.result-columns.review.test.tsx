import { revealHistoryActions } from "./test/history-actions";
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { renderWithHistory as render } from "./test/render-with-history";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import type { DesktopApi } from "./lib/backend";
import type { AudioFileRecord, SavedSearchNode, SearchResponse } from "./contracts";
import { emptyOrganization, type SearchOptions } from "./organization-model";

function deferred<Value>() {
  let resolve!: (value: Value) => void;
  const promise = new Promise<Value>((accept) => { resolve = accept; });
  return { promise, resolve };
}

const baseOptions: SearchOptions = { query: "root", mode: "hybrid", sort: "relevance", filters: {} };
const descriptor = (id = "root", options = baseOptions): SavedSearchNode => ({ id, parentId: null, options, title: id, collapsed: false, offset: 0, total: 401, selectedId: null, scrollTop: 0, createdAt: "2026-09-09T00:00:00Z", updatedAt: "2026-09-09T00:00:00Z" });
const file = (id: number): AudioFileRecord => ({ id, libraryId: "library", path: `E:\\review-fixture-${id}.wav`, fileName: `review-fixture-${id}.wav`, extension: "wav", parentPath: "E:\\", sizeBytes: 12, score: 0.5 });
const response = (id = 1, sessionId = `live-${id}`): SearchResponse => ({ sessionId, results: [file(id)], total: 401, hasMore: true, elapsedMs: 1, totalIsExact: true, warning: null });

function harness(intercept?: (method: string, params: Record<string, unknown>) => unknown, initialNodes = [descriptor()]) {
  const nodes = new Map(initialNodes.map((node) => [node.id, node]));
  const sessions = new Map<string, SearchOptions>();
  const operations: { method: string; params: Record<string, unknown>; cancel: ReturnType<typeof vi.fn> }[] = [];
  let serial = 0;
  const request = vi.fn(async (method: string, params: Record<string, unknown> = {}): Promise<unknown> => {
    if (method === "list_workspaces") return { workspaces: [], activeId: null };
    if (method === "search_result_facets") return null;
    const override = intercept?.(method, params);
    if (override !== undefined) return override;
    if (method === "list_search_nodes") return { version: 1, nodes: [...nodes.values()], activeId: "root", limits: { maxNodes: 32, maxRows: 2000000, maxBytes: 134217728 } };
    if (method === "organization") return emptyOrganization;
    if (method === "jobs") return [];
    if (method === "facets") return { categories: [], history: [] };
    if (method === "health") return { files: 0, vectors: 0, freeBytes: 0 };
    if (method === "preview") return null;
    if (method === "detail") return { ...file(Number(params.file_id)), tags: [], favoriteNote: `note-${params.file_id}` };
    if (method === "search") {
      const sessionId = `session-${++serial}`;
      const options: SearchOptions = params.tree_node_id ? nodes.get(String(params.tree_node_id))!.options : { ...baseOptions, query: String(params.query ?? ""), mode: String(params.mode ?? "hybrid"), referenceId: params.reference_id as number | undefined };
      sessions.set(sessionId, options);
      return response(params.offset ? 2 : 1, sessionId);
    }
    if (method === "save_search_node") {
      const node = { ...descriptor(String(params.node_id), sessions.get(String(params.session_id)) ?? baseOptions), parentId: params.parent_id as string | null };
      nodes.set(node.id, node);
      return node;
    }
    if (method === "update_search_node") {
      const node = { ...nodes.get(String(params.node_id))! };
      for (const field of ["title", "collapsed", "offset"] as const) if (field in params) Object.assign(node, { [field]: params[field] });
      if ("selected_id" in params) node.selectedId = params.selected_id as number | null;
      if ("scroll_top" in params) node.scrollTop = Number(params.scroll_top);
      nodes.set(node.id, node);
      return node;
    }
    if (method === "delete_search_node") {
      const removed = new Set([String(params.node_id)]);
      for (let pass = 0; pass < nodes.size; pass++) for (const node of nodes.values()) if (node.parentId && removed.has(node.parentId)) removed.add(node.id);
      for (const id of removed) nodes.delete(id);
      return { deletedIds: [...removed], activeId: null };
    }
    return {};
  });
  const scheduledRequest = (method: string, params: Record<string, unknown>) => {
    const cancel = vi.fn().mockResolvedValue({ status: "requested" });
    operations.push({ method, params, cancel });
    return Object.assign(request(method, params), { cancel });
  };
  const api = { request, scheduledRequest, listLibraries: async () => [], inspectSoundSeekerIndex: async () => ({ detected: false, libraries: [] }), toAssetUrl: (path: string) => path } as unknown as DesktopApi;
  const calls = (method: string) => request.mock.calls.filter(([name]) => name === method).map(([, params]) => params!);
  return { api, calls, nodes, operations };
}

async function openDuplicate() {
  await screen.findByRole("button", { name: "选择 review-fixture-1.wav" });
  fireEvent.click(screen.getByRole("button", { name: "新栏打开搜索 root" }));
  return screen.findByRole("group", { name: "结果栏 root" });
}

const focusMain = () => fireEvent.click(screen.getByRole("button", { name: "聚焦结果栏 搜索结果" }));
const submit = async (query: string) => {
  fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: query } });
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "应用筛选 / 结果内搜索" })); });
};

beforeEach(() => {
  localStorage.clear();
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue();
});
afterEach(() => { vi.restoreAllMocks(); });

describe("independent result column review regressions", () => {
  it.each(["switch", "new-column"])("invalidates every cached pane after failed exact validation before %s", async (action) => {
    let invalid = false;
    const backend = harness((method, params) => method === "search" && params.tree_node_id && invalid ? Promise.reject(new Error("snapshot identity changed")) : undefined);
    render(<App api={backend.api} />);
    await openDuplicate();
    invalid = true;
    fireEvent.click(screen.getByRole("button", { name: "恢复搜索 root" }));
    await waitFor(() => expect(screen.getAllByText("Error: snapshot identity changed").length).toBeGreaterThan(0));
    expect(screen.queryAllByRole("button", { name: "选择 review-fixture-1.wav" })).toHaveLength(0);
    const count = backend.calls("search").length;
    fireEvent.click(screen.getByRole("button", { name: action === "switch" ? "切换搜索 root" : "新栏打开搜索 root" }));
    await waitFor(() => expect(backend.calls("search")).toHaveLength(count + 1));
    expect(backend.calls("search").every((params) => params.tree_node_id === "root")).toBe(true);
    expect(screen.queryAllByRole("button", { name: "选择 review-fixture-1.wav" })).toHaveLength(0);
  });

  it("exposes bulk tags and favorites with checkbox selection alone", async () => {
    const backend = harness((method) => method === "search" ? { ...response(), results: [file(1), file(2)] } : undefined);
    render(<App api={backend.api} />);
    fireEvent.click(await screen.findByRole("checkbox", { name: "勾选 review-fixture-1.wav" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "勾选 review-fixture-2.wav" }));
    const input = await screen.findByRole("textbox", { name: "批量标签" });
    await waitFor(() => expect(input).toBeEnabled());
    fireEvent.change(input, { target: { value: "metal" } });
    fireEvent.click(screen.getByRole("button", { name: "添加标签" }));
    await waitFor(() => expect(backend.calls("batch_annotate")).toContainEqual({ file_ids: [1, 2], add_tags: ["metal"] }));
    await waitFor(() => expect(screen.getByRole("button", { name: "收藏并保存备注" })).toBeEnabled());
    fireEvent.click(screen.getByRole("button", { name: "收藏并保存备注" }));
    await waitFor(() => expect(backend.calls("batch_annotate")).toContainEqual({ file_ids: [1, 2], favorite: true, note: "note-1" }));
    expect(backend.calls("preview")).toHaveLength(0);
  });

  it("cannot resurrect an invalidated snapshot through a late page response in a pinned pane", async () => {
    const pending = deferred<SearchResponse>();
    let invalid = false;
    const backend = harness((method, params) => {
      if (method !== "search") return undefined;
      if (params.offset === 200) return pending.promise;
      if (invalid && params.tree_node_id) return Promise.reject(new Error("snapshot identity changed"));
    });
    render(<App api={backend.api} />);
    const duplicate = await openDuplicate();
    fireEvent.click(within(duplicate).getByRole("button", { name: "固定结果栏 root" }));
    fireEvent.click(within(duplicate).getByRole("button", { name: "下一页" }));
    await waitFor(() => expect(backend.calls("search").some((params) => params.offset === 200)).toBe(true));
    focusMain();
    invalid = true;
    fireEvent.click(screen.getByRole("button", { name: "恢复搜索 root" }));
    await waitFor(() => expect(screen.getAllByText("Error: snapshot identity changed").length).toBeGreaterThan(0));
    expect(backend.operations.find((operation) => operation.params.offset === 200)!.cancel).toHaveBeenCalled();
    await act(async () => pending.resolve(response(2)));
    expect(screen.queryAllByRole("button", { name: /选择 review-fixture-/ })).toHaveLength(0);
  });

  it("opens bulk editing from the selection toolbar when details were hidden", async () => {
    const backend = harness();
    render(<App api={backend.api} />);
    fireEvent.click(await screen.findByRole("checkbox", { name: "勾选 review-fixture-1.wav" }));
    fireEvent.click(screen.getByRole("button", { name: "隐藏详情" }));
    fireEvent.click(screen.getByRole("button", { name: "标签与收藏" }));
    expect(await screen.findByRole("textbox", { name: "批量标签" })).toBeVisible();
    expect(backend.calls("preview")).toHaveLength(0);
  });

  it("keeps import hidden while capability is pending and ignores an old API response", async () => {
    const pending = deferred<{ supports_soundseeker_import: boolean }>();
    const first = harness(undefined, []);
    first.api.productInfo = () => pending.promise;
    const second = harness(undefined, []);
    second.api.productInfo = async () => ({ supports_soundseeker_import: false });
    const view = render(<App api={first.api} />);
    fireEvent.click(screen.getByRole("button", { name: "库与索引" }));
    expect(screen.queryByRole("button", { name: "导入 SoundSeeker 索引" })).not.toBeInTheDocument();
    view.rerender(<App api={second.api} />);
    await act(async () => pending.resolve({ supports_soundseeker_import: true }));
    expect(screen.queryByRole("button", { name: "导入 SoundSeeker 索引" })).not.toBeInTheDocument();
  });

  it.each([false, true, "failure"])("gates import UI on native product capability %s", async (supported) => {
    const backend = harness(undefined, []);
    backend.api.productInfo = vi.fn().mockImplementation(async () => {
      if (supported === "failure") throw new Error("native unavailable");
      return { supports_soundseeker_import: supported };
    });
    backend.api.inspectSoundSeekerIndex = vi.fn().mockResolvedValue({ detected: false, libraries: [] });
    render(<App api={backend.api} />);
    fireEvent.click(screen.getByRole("button", { name: "库与索引" }));
    await waitFor(() => expect(backend.api.productInfo).toHaveBeenCalled());
    await act(async () => {});
    if (supported === true) {
      fireEvent.click(await screen.findByRole("button", { name: "导入 SoundSeeker 索引" }));
      await waitFor(() => expect(backend.api.inspectSoundSeekerIndex).toHaveBeenCalledTimes(1));
    } else {
      expect(screen.queryByRole("button", { name: "导入 SoundSeeker 索引" })).not.toBeInTheDocument();
      expect(backend.api.inspectSoundSeekerIndex).not.toHaveBeenCalled();
    }
  });

  it.each(["close-main", "disable"])("retains the donor's pending preview when %s rehomes its content", async (action) => {
    const pending = deferred<unknown>();
    const backend = harness((method) => method === "preview" ? pending.promise : undefined);
    render(<App api={backend.api} />);
    const duplicate = await openDuplicate();
    fireEvent.click(within(duplicate).getByRole("button", { name: "选择 review-fixture-1.wav" }));
    const preview = backend.operations.find((operation) => operation.method === "preview")!;
    if (action === "close-main") fireEvent.click(screen.getByRole("button", { name: "关闭结果栏 搜索结果" }));
    else fireEvent.click(screen.getByRole("checkbox", { name: "多栏结果" }));
    expect(preview.cancel).not.toHaveBeenCalled();
    await act(async () => pending.resolve({ path: "E:\\review-preview.wav", duration: 1, peaks: [.1], fileId: 1, sourceIdentity: "review" }));
    expect(within(screen.getByRole("region", { name: "试听播放器" })).getByText("review-fixture-1.wav")).toBeVisible();
    expect(screen.getByLabelText("音频预览")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "播放" })).toBeVisible();
  });

  it("does not persist a background duplicate's page over the focused node cursor", async () => {
    const pending = deferred<SearchResponse>();
    const backend = harness((method, params) => method === "search" && params.offset === 200 ? pending.promise : undefined);
    render(<App api={backend.api} />);
    const duplicate = await openDuplicate();
    fireEvent.click(within(duplicate).getByRole("button", { name: "下一页" }));
    focusMain();
    const main = screen.getByRole("group", { name: "结果栏 搜索结果" });
    fireEvent.click(within(main).getByRole("button", { name: "选择 review-fixture-1.wav" }));
    await waitFor(() => expect(backend.nodes.get("root")).toMatchObject({ offset: 0, selectedId: 1 }));
    await act(async () => { pending.resolve(response(3)); });
    expect(within(duplicate).getByRole("button", { name: "选择 review-fixture-3.wav" })).toBeInTheDocument();
    expect(within(main).getByRole("button", { name: "选择 review-fixture-1.wav" })).toHaveClass("result-row--selected");
    expect(backend.nodes.get("root")).toMatchObject({ offset: 0, selectedId: 1 });
  });

  it("keeps a selected column's pending preview owner when only focus changes", async () => {
    const pending = deferred<unknown>();
    const backend = harness((method) => method === "preview" ? pending.promise : undefined);
    render(<App api={backend.api} />);
    const duplicate = await openDuplicate();
    fireEvent.click(within(duplicate).getByRole("button", { name: "选择 review-fixture-1.wav" }));
    const preview = backend.operations.find((operation) => operation.method === "preview")!;
    expect(preview.cancel).not.toHaveBeenCalled();
    focusMain();
    expect(preview.cancel).not.toHaveBeenCalled();
    await act(async () => { pending.resolve({ path: "E:\\review-preview.wav", duration: 1, peaks: [.1], fileId: 1, sourceIdentity: "review" }); });
    expect(within(screen.getByRole("region", { name: "试听播放器" })).getByText("review-fixture-1.wav")).toBeInTheDocument();
  });

  it.each(["关闭", "收起"])("persists the fallback node when %s changes focused column", async (action) => {
    const other = descriptor("other", { ...baseOptions, query: "other" });
    const backend = harness(undefined, [descriptor(), other]);
    render(<App api={backend.api} />);
    await screen.findByRole("button", { name: "选择 review-fixture-1.wav" });
    const searches = backend.calls("search").length;
    expect(revealHistoryActions(screen.getByRole("group", { name: "搜索操作 other" }))).toHaveFocus();
    expect(backend.calls("search")).toHaveLength(searches);
    fireEvent.click(screen.getByRole("button", { name: "新栏打开搜索 other" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "恢复搜索 other" })).toHaveAttribute("aria-current", "page"));
    await waitFor(() => expect(backend.calls("update_search_node").filter((params) => params.active).at(-1)).toMatchObject({ node_id: "other" }));
    fireEvent.click(screen.getByRole("button", { name: `${action}结果栏 other` }));
    expect(screen.getByRole("button", { name: "恢复搜索 root" })).toHaveAttribute("aria-current", "page");
    await act(async () => {});
    expect(backend.calls("update_search_node").filter((params) => params.active).at(-1)).toMatchObject({ node_id: "root" });
  });

  it("activates a saved audio node in a kind-and-seed lane rather than overwriting pinned main", async () => {
    const similar = descriptor("saved-similar", { ...baseOptions, query: "", mode: "audio", referenceId: 1 });
    const backend = harness(undefined, [descriptor(), similar]);
    render(<App api={backend.api} />);
    await screen.findByRole("button", { name: "选择 review-fixture-1.wav" });
    fireEvent.click(screen.getByRole("button", { name: "固定结果栏 搜索结果" }));
    const searches = backend.calls("search").length;
    expect(revealHistoryActions(screen.getByRole("group", { name: "搜索操作 saved-similar" }))).toHaveFocus();
    expect(backend.calls("search")).toHaveLength(searches);
    fireEvent.click(screen.getByRole("button", { name: "恢复搜索 saved-similar" }));
    await waitFor(() => expect(screen.getByRole("searchbox", { name: "搜索音效" })).toHaveValue(""));
    expect(screen.getAllByRole("group", { name: /^结果栏 / })).toHaveLength(2);
    expect(backend.calls("save_search_node")).toHaveLength(0);
  });

  it("does not submit another column's old note while the focused detail is loading", async () => {
    const pendingDetail = deferred<unknown>();
    const backend = harness((method, params) => method === "detail" && params.file_id === 2 ? pendingDetail.promise : undefined);
    render(<App api={backend.api} />);
    const duplicate = await openDuplicate();
    fireEvent.click(within(duplicate).getByRole("button", { name: "下一页" }));
    await within(duplicate).findByRole("button", { name: "选择 review-fixture-2.wav" });
    focusMain();
    fireEvent.click(within(screen.getByRole("group", { name: "结果栏 搜索结果" })).getByRole("button", { name: "选择 review-fixture-1.wav" }));
    await waitFor(() => expect(screen.getByRole("textbox", { name: "收藏备注" })).toHaveValue("note-1"));
    fireEvent.click(within(duplicate).getByRole("button", { name: "选择 review-fixture-2.wav" }));
    fireEvent.click(screen.getByRole("button", { name: "收藏并保存备注" }));
    expect(backend.calls("batch_annotate")).not.toContainEqual({ file_ids: [2], favorite: true, note: "note-1" });
    await act(async () => { pendingDetail.resolve({ ...file(2), favoriteNote: "note-2", tags: [] }); });
  });

  it("opens an ordinary text search separately from a pinned similarity lane", async () => {
    const backend = harness((method, params) => method === "search" && params.reference_id === 1 ? response(8) : undefined);
    render(<App api={backend.api} />);
    fireEvent.click(await screen.findByRole("button", { name: "选择 review-fixture-1.wav" }));
    fireEvent.click(screen.getByRole("button", { name: "相似音效" }));
    await screen.findByRole("button", { name: "选择 review-fixture-8.wav" });
    fireEvent.click(screen.getByRole("button", { name: "固定结果栏 相似 · review-fixture-1.wav" }));
    await submit("ordinary-text");
    await waitFor(() => expect(backend.calls("search").some((params) => params.query === "ordinary-text")).toBe(true));
    expect(screen.getAllByRole("group", { name: /^结果栏 / })).toHaveLength(3);
    expect(within(screen.getByRole("group", { name: "结果栏 相似 · review-fixture-1.wav" })).getByRole("button", { name: "选择 review-fixture-8.wav" })).toBeInTheDocument();
  });

  it("does not refine an empty failed similarity lane through the origin lane's inherited snapshot", async () => {
    const backend = harness((method, params) => method === "search" && params.reference_id === 1 ? Promise.reject(new Error("review-similarity-failed")) : undefined);
    render(<App api={backend.api} />);
    fireEvent.click(await screen.findByRole("button", { name: "选择 review-fixture-1.wav" }));
    fireEvent.click(screen.getByRole("button", { name: "相似音效" }));
    await screen.findByText("review-similarity-failed");
    expect(within(screen.getByRole("group", { name: "结果栏 相似 · review-fixture-1.wav" })).queryByRole("button", { name: "选择 review-fixture-1.wav" })).toBeNull();
    fireEvent.click(screen.getByRole("checkbox", { name: "在当前全部结果内搜索" }));
    await submit("child-after-failure");
    expect(backend.calls("search")).not.toContainEqual(expect.objectContaining({ query: "child-after-failure", within_session: "session-1" }));
  });

  it("rejects an old same-seed generation after reusing its column ID", async () => {
    const first = deferred<SearchResponse>();
    let requests = 0;
    const backend = harness((method, params) => {
      if (method !== "search" || params.reference_id !== 1) return undefined;
      return ++requests === 1 ? first.promise : response(8);
    });
    render(<App api={backend.api} />);
    fireEvent.click(await screen.findByRole("button", { name: "选择 review-fixture-1.wav" }));
    fireEvent.click(screen.getByRole("button", { name: "相似音效" }));
    await waitFor(() => expect(requests).toBe(1));
    focusMain();
    fireEvent.click(screen.getByRole("button", { name: "相似音效" }));
    await screen.findByRole("button", { name: "选择 review-fixture-8.wav" });
    expect(screen.getAllByRole("group", { name: /^结果栏 / })).toHaveLength(2);
    await act(async () => { first.resolve(response(9)); });
    expect(screen.queryByRole("button", { name: "选择 review-fixture-9.wav" })).toBeNull();
    expect(backend.calls("save_search_node")).toHaveLength(1);
  });

  it("rejects a late refinement after another column deletes its durable parent", async () => {
    const pending = deferred<SearchResponse>();
    const backend = harness((method, params) => method === "search" && params.query === "child" ? pending.promise : undefined);
    render(<App api={backend.api} />);
    await openDuplicate();
    fireEvent.click(screen.getByRole("checkbox", { name: "在当前全部结果内搜索" }));
    await submit("child");
    expect(backend.calls("search").at(-1)).toMatchObject({ within_tree_node_id: "root" });
    focusMain();
    fireEvent.click(screen.getByRole("button", { name: "删除搜索分支 root" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "恢复搜索 root" })).toBeNull());
    await act(async () => { pending.resolve(response(9)); });
    expect(screen.queryByRole("button", { name: "选择 review-fixture-9.wav" })).toBeNull();
    expect(backend.calls("save_search_node")).toHaveLength(0);
  });

  it("fails closed for a stale within-results draft while replacement API tree is unavailable", async () => {
    const pendingSearch = deferred<SearchResponse>();
    const original = harness((method, params) => method === "search" && params.query === "old-child" ? pendingSearch.promise : undefined);
    const app = render(<App api={original.api} />);
    await openDuplicate();
    fireEvent.click(screen.getByRole("checkbox", { name: "在当前全部结果内搜索" }));
    await submit("old-child");
    focusMain();
    const pendingTree = deferred<unknown>();
    const replacement = harness((method) => method === "list_search_nodes" ? pendingTree.promise : undefined);
    app.rerender(<App api={replacement.api} />);
    fireEvent.click(screen.getByRole("button", { name: "聚焦结果栏 root" }));
    await submit("new-child");
    expect(replacement.calls("search")).toHaveLength(0);
    await act(async () => { pendingSearch.resolve(response(9)); });
    expect(screen.queryByRole("button", { name: "选择 review-fixture-9.wav" })).toBeNull();
    expect(replacement.calls("save_search_node")).toHaveLength(0);
  });
});

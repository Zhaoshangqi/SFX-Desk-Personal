import { revealHistoryActions } from "./test/history-actions";
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { renderWithHistory as render } from "./test/render-with-history";
import { describe, expect, it, vi } from "vitest";
import App from "./App";
import type { DesktopApi } from "./lib/backend";
import { emptyOrganization } from "./organization-model";

function deferred<Value>() {
  let resolve!: (value: Value) => void;
  const promise = new Promise<Value>((accept) => { resolve = accept; });
  return { promise, resolve };
}
const options = { query: "root", mode: "hybrid", sort: "relevance", filters: {} };
const descriptor = { id: "root", parentId: null, options, title: "root", collapsed: false, offset: 0, total: 401, selectedId: null, scrollTop: 0, createdAt: "2026-09-09T00:00:00Z", updatedAt: "2026-09-09T00:00:00Z" };
const file = (id: number) => ({ id, libraryId: "library", path: `E:\\fixture-${id}.wav`, fileName: `fixture-${id}.wav`, extension: "wav", parentPath: "E:\\", sizeBytes: 12, score: .5, semanticScore: .6, keywordScore: .7 });
const response = (id = 1) => ({ sessionId: `live-${id}`, results: [file(id)], total: 401, hasMore: true, elapsedMs: 1, totalIsExact: true });
function harness(intercept?: (method: string, params: Record<string, unknown>) => unknown) {
  const nodes = new Map([["root", descriptor]]);
  const request = vi.fn(async (method: string, params: Record<string, unknown> = {}) => {
    if (method === "list_workspaces") return { workspaces: [], activeId: null };
    if (method === "search_result_facets") return null;
    const override = intercept?.(method, params);
    if (override !== undefined) return override;
    if (method === "list_search_nodes") return { version: 1, nodes: [...nodes.values()], activeId: "root", limits: { maxNodes: 32, maxRows: 2000000, maxBytes: 134217728 } };
    if (method === "search") return response(params.offset ? 2 : 1);
    if (method === "organization") return emptyOrganization;
    if (method === "jobs") return [];
    if (method === "facets") return { categories: [], history: [] };
    if (method === "health") return { files: 0, vectors: 0, freeBytes: 0 };
    if (method === "save_search_node") { const node = { ...descriptor, id: String(params.node_id) }; nodes.set(node.id, node); return node; }
    if (method === "update_search_node") return nodes.get(String(params.node_id));
    if (method === "delete_search_node") return { deletedIds: [params.node_id], activeId: null };
    return null;
  });
  const api = { request, listLibraries: async () => [], inspectSoundSeekerIndex: async () => ({ detected: false, libraries: [] }), toAssetUrl: (path: string) => path } as unknown as DesktopApi;
  const calls = (method: string) => request.mock.calls.filter(([name]) => name === method).map(([, params]) => params!);
  return { api, calls };
}
async function openDuplicate() {
  await screen.findByRole("button", { name: "选择 fixture-1.wav" });
  const toggle = screen.getByRole("checkbox", { name: "多栏结果" });
  if (!(toggle as HTMLInputElement).checked) fireEvent.click(toggle);
  expect(revealHistoryActions(screen.getByRole("group", { name: "搜索操作 root" }))).toHaveFocus();
  fireEvent.click(screen.getByRole("button", { name: "新栏打开搜索 root" }));
  return screen.findByRole("group", { name: "结果栏 root" });
}

describe("independent result columns", () => {
  it("marks a background column's batch stopped immediately when the API changes", async () => {
    const pending = deferred<ReturnType<typeof response>>();
    const backend = harness((method, params) => method === "search" && params.query === "slow-batch" ? pending.promise : undefined);
    const app = render(<App api={backend.api} />);
    await openDuplicate();
    fireEvent.click(screen.getByRole("button", { name: "批量搜索" }));
    fireEvent.change(screen.getByLabelText("批量查询内容"), { target: { value: "slow-batch\nnext-batch" } });
    fireEvent.click(screen.getByRole("button", { name: "执行批量" }));
    await waitFor(() => expect(backend.calls("search").some((params) => params.query === "slow-batch")).toBe(true));
    fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
    fireEvent.click(screen.getByRole("button", { name: "聚焦结果栏 搜索结果" }));
    const replacement = harness();
    app.rerender(<App api={replacement.api} />);
    fireEvent.click(screen.getByRole("button", { name: "聚焦结果栏 root" }));
    fireEvent.click(screen.getByRole("button", { name: "批量搜索" }));
    expect(screen.getByText("slow-batch · 已停止（结果不保留）")).toBeVisible();
    expect(screen.getByText("next-batch · 已停止（结果不保留）")).toBeVisible();
    await act(async () => pending.resolve(response(9)));
    expect(backend.calls("save_search_node")).toHaveLength(0);
    expect(backend.calls("search").some((params) => params.query === "next-batch")).toBe(false);
  });

  it("activates a visible cached tree node without replaying its search", async () => {
    const backend = harness();
    render(<App api={backend.api} />);
    await openDuplicate();
    fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: "unexecuted draft" } });
    fireEvent.click(screen.getByRole("button", { name: "切换搜索 root" }));
    expect(screen.getByRole("searchbox", { name: "搜索音效" })).toHaveValue("root");
    expect(backend.calls("search")).toHaveLength(1);
    expect(backend.calls("save_search_node")).toHaveLength(0);
  });

  it("shares metadata edits without replacing each column's query-dependent scores", async () => {
    const backend = harness((method) => method === "annotate" ? { ...file(1), favorite: true, semanticScore: null, score: null } : undefined);
    render(<App api={backend.api} />);
    const second = await openDuplicate();
    fireEvent.click(within(second).getByRole("button", { name: "选择 fixture-1.wav" }));
    fireEvent.click(within(screen.getByRole("complementary", { name: "音效详情" })).getByRole("button", { name: "收藏" }));
    await screen.findByRole("button", { name: "取消收藏" });
    expect(screen.getByText("0.6000")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "聚焦结果栏 搜索结果" }));
    fireEvent.click(within(screen.getByRole("group", { name: "结果栏 搜索结果" })).getByRole("button", { name: "选择 fixture-1.wav" }));
    expect(screen.getByRole("button", { name: "取消收藏" })).toBeVisible();
    expect(screen.getByText("0.6000")).toBeVisible();
    expect(backend.calls("search")).toHaveLength(1);
  });

  it("breadcrumb home resets only the focused browse view and preserves the tree and other column", async () => {
    const backend = harness();
    render(<App api={backend.api} />);
    const second = await openDuplicate();
    fireEvent.click(within(second).getByRole("button", { name: "选择 fixture-1.wav" }));
    fireEvent.click(screen.getByRole("button", { name: "返回全部素材" }));
    await waitFor(() => expect(backend.calls("search")).toHaveLength(2));
    expect(backend.calls("search")[1]).toMatchObject({ query: "", mode: "keyword", sort: "name", filters: {} });
    expect(backend.calls("search")[1]).not.toHaveProperty("within_tree_node_id");
    expect(screen.getByRole("searchbox", { name: "搜索音效" })).toHaveValue("");
    expect(screen.getByRole("button", { name: "切换搜索 root" })).toBeVisible();
    expect(backend.calls("delete_search_node")).toHaveLength(0);
    expect(backend.calls("save_search_node")).toHaveLength(0);
    expect(within(screen.getByRole("group", { name: "结果栏 搜索结果" })).getByRole("button", { name: "选择 fixture-1.wav" })).toBeVisible();
  });

  it("removes every deleted-node cursor and returns only the focused column to the catalog", async () => {
    const backend = harness((method, params) => method === "search" && params.query === "" ? response(3) : undefined);
    render(<App api={backend.api} />);
    await openDuplicate();
    fireEvent.click(screen.getByRole("button", { name: "固定结果栏 root" }));
    fireEvent.click(screen.getByRole("button", { name: "聚焦结果栏 搜索结果" }));
    expect(revealHistoryActions(screen.getByRole("group", { name: "搜索操作 root" }))).toHaveFocus();
    fireEvent.click(screen.getByRole("button", { name: "删除搜索分支 root" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "切换搜索 root" })).toBeNull());
    expect(await within(screen.getByRole("group", { name: "结果栏 搜索结果" })).findByRole("button", { name: "选择 fixture-3.wav" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "选择 fixture-1.wav" })).toBeNull();
    expect(within(screen.getByRole("group", { name: "结果栏 root" })).queryByRole("button", { name: "选择 fixture-3.wav" })).toBeNull();
    expect(backend.calls("search")[1]).toEqual({ query: "", mode: "keyword", sort: "name", filters: {}, offset: 0, limit: 200 });
    expect(backend.calls("save_search_node")).toHaveLength(0);
    expect(screen.queryByLabelText(/^结果栏游标 /)).toBeNull();
    expect(screen.getByRole("button", { name: "关闭结果栏 root" })).toBeDisabled();
  });

  it("disabling multicolumn retains the focused view and pin without deleting nodes", async () => {
    const backend = harness();
    render(<App api={backend.api} />);
    const second = await openDuplicate();
    fireEvent.click(within(second).getByRole("button", { name: "下一页" }));
    await within(second).findByRole("button", { name: "选择 fixture-2.wav" });
    fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: "retained draft" } });
    fireEvent.click(screen.getByRole("button", { name: "固定结果栏 root" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "多栏结果" }));
    expect(screen.getAllByRole("group", { name: /^结果栏 / })).toHaveLength(1);
    expect(screen.getByRole("button", { name: "选择 fixture-2.wav" })).toBeVisible();
    expect(screen.getByRole("searchbox", { name: "搜索音效" })).toHaveValue("retained draft");
    expect(screen.getByRole("button", { name: "关闭结果栏 root" })).toBeDisabled();
    expect(backend.calls("search")).toHaveLength(2);
    expect(backend.calls("delete_search_node")).toHaveLength(0);
    fireEvent.click(screen.getByRole("checkbox", { name: "多栏结果" }));
    expect(screen.getAllByRole("group", { name: /^结果栏 / })).toHaveLength(1);
  });

  it("keeps independent scroll positions across focus and collapse", async () => {
    const backend = harness();
    render(<App api={backend.api} />);
    const second = await openDuplicate();
    const secondTable = within(second).getByRole("list");
    fireEvent.scroll(secondTable, { target: { scrollTop: 87 } });
    fireEvent.click(screen.getByRole("button", { name: "聚焦结果栏 搜索结果" }));
    const main = screen.getByRole("group", { name: "结果栏 搜索结果" });
    fireEvent.scroll(within(main).getByRole("list"), { target: { scrollTop: 23 } });
    fireEvent.click(screen.getByRole("button", { name: "收起结果栏 root" }));
    fireEvent.click(screen.getByRole("tab", { name: "切换到结果栏 root" }));
    expect(within(second).getByRole("list").scrollTop).toBe(87);
    expect(within(main).getByRole("list").scrollTop).toBe(23);
    expect(backend.calls("search")).toHaveLength(1);
  });

  it("opens internal similarity in a seeded lane and never overwrites a pinned match", async () => {
    const backend = harness();
    render(<App api={backend.api} />);
    fireEvent.click(await screen.findByRole("button", { name: "选择 fixture-1.wav" }));
    fireEvent.click(screen.getByRole("button", { name: "相似音效" }));
    await waitFor(() => expect(screen.getAllByRole("group", { name: /^结果栏 / })).toHaveLength(2));
    await waitFor(() => expect(backend.calls("search")).toHaveLength(2));
    expect(backend.calls("search")[1]).toMatchObject({ reference_id: 1, mode: "audio" });
    fireEvent.click(screen.getByRole("button", { name: "固定结果栏 相似 · fixture-1.wav" }));
    fireEvent.click(screen.getByRole("button", { name: "聚焦结果栏 搜索结果" }));
    fireEvent.click(screen.getByRole("button", { name: "相似音效" }));
    await waitFor(() => expect(screen.getAllByRole("group", { name: /^结果栏 / })).toHaveLength(3));
    expect(backend.calls("delete_search_node")).toHaveLength(0);
  });

  it("opens cached node without inference and keeps drafts, selection, checks and pages independent", async () => {
    const backend = harness();
    render(<App api={backend.api} />);
    const second = await openDuplicate();
    expect(backend.calls("search")).toHaveLength(1);
    fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: "second draft" } });
    fireEvent.click(within(second).getByRole("button", { name: "选择 fixture-1.wav" }));
    fireEvent.click(within(second).getByRole("checkbox", { name: "勾选 fixture-1.wav" }));
    fireEvent.click(screen.getByRole("button", { name: "聚焦结果栏 搜索结果" }));
    expect(screen.getByRole("searchbox", { name: "搜索音效" })).toHaveValue("root");
    const main = screen.getByRole("group", { name: "结果栏 搜索结果" });
    expect(within(main).getByRole("checkbox", { name: "勾选 fixture-1.wav" })).not.toBeChecked();
    expect(within(main).getByRole("button", { name: "选择 fixture-1.wav" })).not.toHaveClass("result-row--selected");
    fireEvent.click(within(main).getByRole("button", { name: "下一页" }));
    await within(main).findByRole("button", { name: "选择 fixture-2.wav" });
    expect(within(second).getByRole("button", { name: "选择 fixture-1.wav" })).toHaveClass("result-row--selected");
    fireEvent.click(screen.getByRole("button", { name: "聚焦结果栏 root" }));
    expect(screen.getByRole("searchbox", { name: "搜索音效" })).toHaveValue("second draft");
    expect(backend.calls("search")).toHaveLength(2);
    expect(backend.calls("search")[1]).toEqual({ session_id: "live-1", limit: 200, offset: 200 });
  });

  it("delivers background paging only to its origin without stealing the focused tree cursor", async () => {
    const pending = deferred<ReturnType<typeof response>>();
    const backend = harness((method, params) => method === "search" && params.offset === 200 ? pending.promise : undefined);
    render(<App api={backend.api} />);
    const second = await openDuplicate();
    fireEvent.click(within(second).getByRole("button", { name: "下一页" }));
    fireEvent.click(screen.getByRole("button", { name: "聚焦结果栏 搜索结果" }));
    await act(async () => pending.resolve(response(3)));
    expect(within(second).getByRole("button", { name: "选择 fixture-3.wav" })).toBeVisible();
    expect(within(screen.getByRole("group", { name: "结果栏 搜索结果" })).getByRole("button", { name: "选择 fixture-1.wav" })).toBeVisible();
    expect(screen.getByRole("button", { name: "聚焦结果栏 搜索结果" })).toHaveAttribute("aria-pressed", "true");
  });

  it("ignores closed-column responses and keeps nodes while closing and rehoming main", async () => {
    const pending = deferred<ReturnType<typeof response>>();
    const backend = harness((method, params) => method === "search" && params.offset === 200 ? pending.promise : undefined);
    render(<App api={backend.api} />);
    const second = await openDuplicate();
    fireEvent.click(within(second).getByRole("button", { name: "下一页" }));
    fireEvent.click(screen.getByRole("button", { name: "固定结果栏 root" }));
    expect(screen.getByRole("button", { name: "关闭结果栏 root" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "关闭结果栏 搜索结果" }));
    await waitFor(() => expect(screen.getAllByRole("group", { name: /^结果栏 / })).toHaveLength(1));
    await act(async () => pending.resolve(response(9)));
    expect(screen.queryByRole("button", { name: "选择 fixture-9.wav" })).toBeNull();
    expect(screen.getByRole("button", { name: "搜索" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "选择 fixture-1.wav" })).toBeVisible();
    expect(screen.getByRole("button", { name: "切换搜索 root" })).toBeVisible();
    expect(backend.calls("delete_search_node")).toHaveLength(0);
  });
});

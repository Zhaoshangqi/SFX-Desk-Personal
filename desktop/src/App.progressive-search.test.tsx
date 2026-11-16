import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import App from "./App";
import type { DesktopApi } from "./lib/backend";
import type { SearchResponse } from "./contracts";

const file = (id: number) => ({ id, libraryId: "fixture", fileName: `${id}.wav`, path: `E:\\fixture\\${id}.wav`, parentPath: "E:\\fixture", extension: "wav", sizeBytes: 40, score: null });
const final: SearchResponse = { sessionId: "exact", results: [file(3)], total: 401, totalIsExact: true, hasMore: true, elapsedMs: 1, warning: null };
function deferred<Value>() {
  let resolve!: (value: Value) => void;
  let reject!: (reason: Error) => void;
  const promise = new Promise<Value>((accept, fail) => { resolve = accept; reject = fail; });
  return { promise, resolve, reject };
}
function backend(supported = true, annState?: string) {
  const searches: ReturnType<typeof deferred<SearchResponse>>[] = [];
  const polls: ReturnType<typeof deferred<unknown>>[] = [];
  const request = vi.fn(async (method: string, _params?: Record<string, unknown>) => {
    if (method === "list_workspaces") return { activeId: null, workspaces: [{ id: "other", name: "Other", libraryIds: ["fixture"] }] };
    if (method === "select_workspace") return { activeId: "other", workspaces: [{ id: "other", name: "Other", libraryIds: ["fixture"] }] };
    if (method === "list_search_nodes") return { version: 1, nodes: [], activeId: null, limits: {} };
    if (method === "health") return { files: 401, vectors: 401, freeBytes: 0, capabilities: supported ? { progressiveSearch: 1 } : {}, ...(annState ? { annPreview: { state: annState } } : {}) };
    if (method === "jobs") return [];
    if (method === "search_progress") { const pending = deferred<unknown>(); polls.push(pending); return pending.promise; }
    return new Promise(() => {});
  });
  const scheduledRequest = vi.fn((method: string, _params: Record<string, unknown>) => {
    if (method !== "search") return new Promise(() => {});
    const pending = deferred<SearchResponse>(); searches.push(pending);
    return Object.assign(pending.promise, { cancel: vi.fn().mockResolvedValue({ status: "requested" }) });
  });
  return { api: { request, scheduledRequest, listLibraries: async () => [], toAssetUrl: (path: string) => path } as unknown as DesktopApi, searches, polls, request, scheduledRequest };
}
const submit = (query: string) => {
  const input = screen.getByRole("searchbox", { name: "搜索音效" });
  fireEvent.change(input, { target: { value: query } });
  fireEvent.submit(input.closest("form")!);
};
const progress = (revision = 1) => ({ version: 1, state: "provisional", revision, stage: "ann", results: [file(2)], approximate: true, total: null });
async function start(test: ReturnType<typeof backend>) {
  const view = render(<App api={test.api} />);
  testView = view;
  await waitFor(() => expect(test.request).toHaveBeenCalledWith("health"));
  await act(async () => {});
  submit("door");
  await waitFor(() => expect(test.scheduledRequest.mock.calls.some(([method, params]) => method === "search" && params.query === "door")).toBe(true));
  return test.searches.at(-1)!;
}
beforeEach(() => localStorage.clear());
let testView: ReturnType<typeof render>;

it("shows read-only temporary approximate rows without saving them, then publishes only the final response", async () => {
  const test = backend();
  const search = await start(test);
  const params = test.scheduledRequest.mock.calls.find(([, params]) => params.query === "door")![1];
  expect(params.progress_id).toMatch(/^[a-zA-Z0-9_-]{16,80}$/);
  await waitFor(() => expect(test.polls).toHaveLength(1));
  await act(async () => { test.polls[0].resolve(progress()); });
  const preview = screen.getByRole("region", { name: "临时搜索预览" });
  expect(preview).toHaveTextContent("近似");
  expect(preview).toHaveTextContent("完整搜索仍在运行");
  expect(within(preview).getByText("2.wav")).toBeVisible();
  expect(within(preview).queryByRole("button", { name: "选择 2.wav" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: /^导出/ })).toBeDisabled();
  expect(screen.getByRole("button", { name: "应用筛选 / 结果内搜索" })).toBeDisabled();
  expect(test.request.mock.calls.some(([method]) => method === "save_search_node")).toBe(false);
  await act(async () => { search.resolve(final); });
  expect(screen.queryByRole("region", { name: "临时搜索预览" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "选择 3.wav" })).toBeVisible();
  expect(screen.getByRole("button", { name: "下一页" })).toBeEnabled();
  fireEvent.click(screen.getByRole("button", { name: "下一页" }));
  await waitFor(() => expect(test.scheduledRequest.mock.calls.at(-1)![1]).toMatchObject({ offset: 200 }));
  expect(test.scheduledRequest.mock.calls.at(-1)![1]).not.toHaveProperty("progress_id");
});

it.each(["cancel", "failure", "workspace", "api"])("clears provisional rows on %s and ignores late polling", async (action) => {
  const test = backend();
  const search = await start(test);
  await waitFor(() => expect(test.polls).toHaveLength(1));
  await act(async () => { test.polls[0].resolve({ ...progress(), approximate: false }); });
  expect(screen.getByRole("region", { name: "临时搜索预览" })).toHaveTextContent("临时候选");
  await waitFor(() => expect(test.polls).toHaveLength(2));
  if (action === "cancel") fireEvent.click(screen.getByRole("button", { name: "取消当前搜索" }));
  if (action === "failure") await act(async () => { search.reject(new Error("search failed")); });
  if (action === "workspace") fireEvent.change(screen.getByRole("combobox", { name: "搜索工作区" }), { target: { value: "other" } });
  if (action === "api") testView.rerender(<App api={backend().api} />);
  expect(screen.queryByRole("region", { name: "临时搜索预览" })).not.toBeInTheDocument();
  await act(async () => { test.polls[1].resolve(progress(2)); if (action !== "failure") search.resolve(final); });
  expect(screen.queryByText("2.wav")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "选择 3.wav" })).not.toBeInTheDocument();
});

it("does not enable progress on old workers", async () => {
  const test = backend(false);
  const search = await start(test);
  expect(test.scheduledRequest.mock.calls.find(([, params]) => params.query === "door")![1]).not.toHaveProperty("progress_id");
  await act(async () => { search.resolve(final); });
  expect(test.polls).toHaveLength(0);
  expect(screen.queryByLabelText("近似预览加速索引状态")).not.toBeInTheDocument();
});

it.each([["building", "准备中"], ["ready", "已就绪"], ["unavailable", "不可用"]])("shows optional ANN %s status from existing health only", async (state, label) => {
  const test = backend(true, state);
  await start(test);
  expect(screen.getByLabelText("近似预览加速索引状态")).toHaveTextContent(`近似预览加速索引${label}；此状态不代表完整搜索引擎就绪`);
  expect(test.request.mock.calls.some(([method]) => method.includes("ann"))).toBe(false);
});

it("ignores old polls and old final replies after replacement, falling back when the progress RPC fails", async () => {
  const test = backend();
  const old = await start(test);
  await waitFor(() => expect(test.polls).toHaveLength(1));
  submit("new");
  await waitFor(() => expect(test.polls).toHaveLength(2));
  await act(async () => { test.polls[0].resolve(progress()); old.resolve(final); test.polls[1].reject(new Error("unsupported RPC")); });
  expect(screen.queryByRole("region", { name: "临时搜索预览" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "选择 3.wav" })).not.toBeInTheDocument();
  await act(async () => { test.searches.at(-1)!.resolve(final); });
  expect(screen.getByRole("button", { name: "选择 3.wav" })).toBeVisible();
});

it.each(["focus", "close"])("preserves main-search opt-in across the new-column wrapper and invalidates on column %s", async (action) => {
  const test = backend();
  const first = await start(test);
  await act(async () => { first.resolve(final); });
  fireEvent.click(screen.getByRole("button", { name: "选择 3.wav" }));
  fireEvent.click(screen.getByRole("button", { name: "相似音效" }));
  await waitFor(() => expect(test.scheduledRequest.mock.calls.some(([, params]) => params.reference_id === 3)).toBe(true));
  expect(test.scheduledRequest.mock.calls.find(([, params]) => params.reference_id === 3)![1]).not.toHaveProperty("progress_id");
  await act(async () => { test.searches.at(-1)!.resolve({ ...final, sessionId: "similar" }); });
  submit("wrapped");
  await waitFor(() => expect(test.scheduledRequest.mock.calls.some(([, params]) => params.query === "wrapped")).toBe(true));
  const wrapped = test.searches.at(-1)!;
  const tokens = test.scheduledRequest.mock.calls.map(([, params]) => params.progress_id).filter(Boolean);
  expect(tokens).toHaveLength(2);
  expect(new Set(tokens).size).toBe(2);
  await waitFor(() => expect(test.polls).toHaveLength(1));
  if (action === "focus") fireEvent.click(screen.getByRole("button", { name: "聚焦结果栏 搜索结果" }));
  else fireEvent.click(screen.getByRole("button", { name: "关闭结果栏 wrapped" }));
  await act(async () => { test.polls[0].resolve(progress()); wrapped.resolve({ ...final, results: [file(9)] }); });
  expect(screen.queryByRole("region", { name: "临时搜索预览" })).not.toBeInTheDocument();
  if (action === "close") expect(screen.queryByRole("button", { name: "选择 9.wav" })).not.toBeInTheDocument();
});

it("disables detail actions from the old selection while preview is visible", async () => {
  const test = backend();
  const first = await start(test);
  await act(async () => { first.resolve(final); });
  fireEvent.click(screen.getByRole("button", { name: "选择 3.wav" }));
  submit("next");
  await waitFor(() => expect(test.polls.length).toBeGreaterThan(0));
  await act(async () => { test.polls.at(-1)!.resolve(progress()); });
  expect(screen.getByRole("button", { name: "相似音效" })).toBeDisabled();
  expect(screen.getByRole("button", { name: /^导出/ })).toBeDisabled();
  expect(screen.getByRole("button", { name: "下一页" })).toBeDisabled();
});

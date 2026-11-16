import { revealHistoryActions } from "./test/history-actions";
import { act, fireEvent, screen, within } from "@testing-library/react";
import { renderWithHistory as render } from "./test/render-with-history";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { AppColumns } from "./app-result-columns";
import type { DesktopApi } from "./lib/backend";
import { emptyOrganization } from "./organization-model";
import App from "./App";

const observed = vi.hoisted(() => ({ columns: null as AppColumns | null, notifications: 0 }));
vi.mock("./app-result-columns", async (original) => {
  const actual = await original<typeof import("./app-result-columns")>();
  return { ...actual, createAppColumns: () => {
    const columns = actual.createAppColumns();
    columns.subscribe(() => { observed.notifications += 1; });
    observed.columns = columns;
    return columns;
  } };
});
vi.mock("./WaveformPlayer", () => ({ default: () => null }));

function deferred<Value>() {
  let resolve!: (value: Value) => void;
  const promise = new Promise<Value>((accept) => { resolve = accept; });
  return { promise, resolve };
}
const descriptor = (id: string, scrollTop = 0) => ({ id, parentId: null, options: { query: id, mode: "hybrid", sort: "relevance", filters: {} }, title: id, collapsed: false, offset: 0, total: 401, selectedId: null, scrollTop, createdAt: "2026-09-09", updatedAt: "2026-09-09" });
const response = (offset = 0) => ({ sessionId: `session-${offset}`, results: [{ id: offset + 1, libraryId: "library", path: "E:\\scroll-fixture.wav", fileName: `scroll-${offset}.wav`, extension: "wav", parentPath: "E:\\", sizeBytes: 12, score: .5 }], total: 401, hasMore: true, elapsedMs: 1, totalIsExact: true });
function harness(intercept?: (method: string, params: Record<string, unknown>) => unknown, initialScroll = 0) {
  const nodes = new Map([descriptor("root", initialScroll), descriptor("other", 54)].map((node) => [node.id, node]));
  const request = vi.fn(async (method: string, params: Record<string, unknown> = {}): Promise<unknown> => {
    if (method === "list_workspaces") return { workspaces: [], activeId: null };
    if (method === "search_result_facets") return null;
    const override = intercept?.(method, params);
    if (override !== undefined) return override;
    if (method === "list_search_nodes") return { version: 1, nodes: [...nodes.values()], activeId: "root", limits: { maxNodes: 32, maxRows: 2000000, maxBytes: 134217728 } };
    if (method === "search") return response(Number(params.offset ?? 0));
    if (method === "save_search_node") {
      const node = descriptor(String(params.node_id));
      nodes.set(node.id, node);
      return node;
    }
    if (method === "update_search_node") {
      const node = { ...nodes.get(String(params.node_id))! };
      if ("scroll_top" in params) node.scrollTop = Number(params.scroll_top);
      if ("offset" in params) node.offset = Number(params.offset);
      nodes.set(node.id, node);
      return node;
    }
    if (method === "organization") return emptyOrganization;
    if (method === "jobs") return [];
    if (method === "facets") return { categories: [], history: [] };
    return null;
  });
  const api = { request, listLibraries: async () => [], inspectSoundSeekerIndex: async () => ({ detected: false, libraries: [] }), toAssetUrl: (path: string) => path } as unknown as DesktopApi;
  const updates = () => request.mock.calls.filter(([method, params]) => method === "update_search_node" && params !== undefined && "scroll_top" in params).map(([, params]) => params!);
  return { api, nodes, updates };
}
const table = (name = "搜索结果") => screen.getByRole("group", { name: `结果栏 ${name}` }).querySelector<HTMLDivElement>(".result-table")!;
const scroll = async (position: number, name = "搜索结果") => act(async () => { fireEvent.scroll(table(name), { target: { scrollTop: position } }); });
const frames: FrameRequestCallback[] = [];
const flushFrames = async () => act(async () => { for (const callback of frames.splice(0)) callback(0); });
const settle = async () => { await act(async () => { await vi.advanceTimersByTimeAsync(1000); }); await flushFrames(); };
async function start(backend = harness()) {
  const app = render(<App api={backend.api} />);
  await screen.findByRole("button", { name: "选择 scroll-0.wav" });
  await act(async () => {});
  await flushFrames();
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  return { ...backend, ...app };
}
async function duplicate() {
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "新栏打开搜索 root" })); });
}
beforeEach(() => {
  localStorage.clear();
  frames.length = 0;
  vi.spyOn(window, "requestAnimationFrame").mockImplementation((callback) => { frames.push(callback); return frames.length; });
});
afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); });

it("coalesces 100 browser scroll events into one publication and one final node write", async () => {
  const backend = await start();
  const initial = observed.notifications;
  const writes = backend.updates().length;
  for (let position = 1; position <= 100; position++) await scroll(position);
  const burstNotifications = observed.notifications - initial;
  const burstWrites = backend.updates().length - writes;
  await settle();
  console.info("scroll-burst-counts", { events: 100, burstNotifications, burstWrites, settledNotifications: observed.notifications - initial, settledWrites: backend.updates().length - writes });
  expect(burstNotifications).toBe(0);
  expect(burstWrites).toBe(0);
  expect(observed.notifications - initial).toBe(1);
  expect(backend.updates().slice(writes)).toEqual([{ node_id: "root", scroll_top: 100 }]);
  expect(observed.columns!.focused().view.scrollTop).toBe(100);
  const settled = observed.notifications;
  for (let repeat = 0; repeat < 100; repeat++) await scroll(100);
  await settle();
  expect(observed.notifications).toBe(settled);
  expect(backend.updates()).toHaveLength(writes + 1);
});

it("flushes the latest position before cloning and before focus changes", async () => {
  await start();
  await scroll(123);
  await duplicate();
  expect(table("root").scrollTop).toBe(123);
  await scroll(246, "root");
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "聚焦结果栏 搜索结果" })); });
  expect(table().scrollTop).toBe(123);
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "聚焦结果栏 root" })); });
  await settle();
  expect(table("root").scrollTop).toBe(246);
  expect(observed.columns!.focused().view.scrollTop).toBe(246);
});

it("flushes a similarity lane before an ordinary search opens a separate column", async () => {
  const backend = harness();
  Object.assign(backend.nodes.get("other")!.options, { mode: "audio", referenceId: 1 });
  await start(backend);
  await act(async () => { expect(revealHistoryActions(screen.getByRole("group", { name: "搜索操作 other" }))).toHaveFocus(); });
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "恢复搜索 other" })); });
  await flushFrames();
  await scroll(161, "other");
  await act(async () => { fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: "ordinary-text" } }); });
  await act(async () => { fireEvent.submit(screen.getByRole("form", { name: "搜索控制" })); });
  expect(observed.columns!.getSnapshot().columns.find((column) => column.name === "other")!.view.scrollTop).toBe(161);
  expect(backend.nodes.get("other")!.scrollTop).toBe(161);
  await settle();
  expect(backend.nodes.get("other")!.scrollTop).toBe(161);
});

it.each(["close-main", "disable"])("flushes a donor before %s rehomes its view", async (action) => {
  await start();
  await duplicate();
  await scroll(192, "root");
  await act(async () => { fireEvent.click(action === "close-main" ? screen.getByRole("button", { name: "关闭结果栏 搜索结果" }) : screen.getByRole("checkbox", { name: "多栏结果" })); });
  expect(observed.columns!.focused().view.scrollTop).toBe(192);
  expect(table("root").scrollTop).toBe(192);
  await settle();
  expect(observed.columns!.focused().view.scrollTop).toBe(192);
});

it("retains a collapsed pane without overwriting the fallback node cursor later", async () => {
  const backend = await start();
  await duplicate();
  await scroll(159, "root");
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "收起结果栏 root" })); });
  await settle();
  expect(backend.nodes.get("root")!.scrollTop).toBe(0);
  await act(async () => { fireEvent.click(screen.getByRole("tab", { name: "切换到结果栏 root" })); });
  expect(table("root").scrollTop).toBe(159);
});

it("cannot apply a pending old-page scroll after a new page is accepted", async () => {
  const page = deferred<ReturnType<typeof response>>();
  const backend = await start(harness((method, params) => method === "search" && params.offset === 200 ? page.promise : undefined));
  await scroll(129);
  await act(async () => { fireEvent.click(within(screen.getByRole("group", { name: "结果栏 搜索结果" })).getByRole("button", { name: "下一页" })); });
  await scroll(178);
  await act(async () => { page.resolve(response(200)); });
  const afterPage = backend.updates().length;
  await settle();
  expect(table().scrollTop).toBe(0);
  expect(observed.columns!.focused().view).toMatchObject({ pageOffset: 200, scrollTop: 0 });
  expect(backend.nodes.get("root")).toMatchObject({ offset: 200, scrollTop: 0 });
  expect(backend.updates()).toHaveLength(afterPage);
});

it("saves the departing node's last scroll while a restore is pending", async () => {
  const restore = deferred<ReturnType<typeof response>>();
  const backend = await start(harness((method, params) => method === "search" && params.tree_node_id === "other" ? restore.promise : undefined));
  await scroll(129);
  await act(async () => { expect(revealHistoryActions(screen.getByRole("group", { name: "搜索操作 other" }))).toHaveFocus(); });
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "恢复搜索 other" })); });
  await scroll(178);
  await act(async () => { restore.resolve(response()); });
  await settle();
  expect(backend.nodes.get("root")!.scrollTop).toBe(178);
  expect(backend.nodes.get("other")!.scrollTop).toBe(54);
  expect(table().scrollTop).toBe(54);
});

it("flushes on API teardown but never runs an old timer against the replacement", async () => {
  const first = await start();
  await scroll(97);
  const second = harness(undefined, 54);
  await act(async () => { first.rerender(<App api={second.api} />); });
  expect(first.nodes.get("root")!.scrollTop).toBe(97);
  const oldWrites = first.updates().length;
  await settle();
  expect(first.updates()).toHaveLength(oldWrites);
  expect(second.nodes.get("root")!.scrollTop).toBe(54);
  expect(table().scrollTop).toBe(54);
});

it("flushes the final position at unmount and cancels the deferred callback", async () => {
  const backend = await start();
  await scroll(97);
  backend.unmount();
  expect(backend.nodes.get("root")!.scrollTop).toBe(97);
  const writes = backend.updates().length;
  const notifications = observed.notifications;
  await settle();
  expect(backend.updates()).toHaveLength(writes);
  expect(observed.notifications).toBe(notifications);
});

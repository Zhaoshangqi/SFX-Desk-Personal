import { StrictMode } from "react";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, expectTypeOf, it, vi } from "vitest";
import App from "./App";
import HistoryPersistenceStatus from "./HistoryPersistenceStatus";
import Organizer from "./Organizer";
import type { Health, SearchResponse } from "./contracts";
import type { DesktopApi } from "./lib/backend";
import { emptyOrganization, type OrganizationSummary } from "./organization-model";

type HistorySummary = NonNullable<Health["searchHistory"]>;

const settled: HistorySummary = { version: 1, pending: 0, failed: 0, committed: 4, admissionClosed: false, projectorRunning: true, diagnostic: null };
const health: Health = { files: 0, vectors: 0, dataRoot: "E:\\fixtures\\history", modelRoot: "E:\\fixtures\\models", freeBytes: 1000 };
const response: SearchResponse = { results: [], total: 0, hasMore: false, warning: null, elapsedMs: 1, totalIsExact: true };
const pendingReceipt: NonNullable<SearchResponse["historyReceipt"]> = { receiptId: "retained-receipt", state: "pending", durable: true, usedAt: "2026-09-08T01:00:00Z", error: null };
const failedEntry: OrganizationSummary["searchHistory"][number] = {
  options: { query: "retained history", mode: "keyword", filters: {}, sort: "relevance" },
  usedAt: "2026-09-08T01:00:00Z", receiptId: "retained-receipt", historyState: "failed",
};

function deferred<Result>() {
  let resolve!: (value: Result) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<Result>((accept, fail) => { resolve = accept; reject = fail; });
  return { promise, resolve, reject };
}

function harness(summary?: HistorySummary) {
  const values = { health: { ...health, ...(summary ? { searchHistory: summary } : {}) }, organization: emptyOrganization };
  const holds = new Map<string, ReturnType<typeof deferred<unknown>>[]>();
  const request = vi.fn((method: string, _params?: Record<string, unknown>): Promise<unknown> => {
    if (method === "list_workspaces") return Promise.resolve({ workspaces: [], activeId: null });
    if (method === "search_result_facets") return Promise.resolve(null);
    const held = holds.get(method)?.shift();
    if (held) return held.promise;
    if (method === "health") return Promise.resolve(values.health);
    if (method === "organization") return Promise.resolve(values.organization);
    if (method === "jobs") return Promise.resolve([]);
    if (method === "facets") return Promise.resolve({ categories: [], history: [] });
    if (method === "search") return Promise.resolve(response);
    if (method === "retry_search_history") return Promise.resolve(settled);
    throw new Error(`Unexpected history fixture method: ${method}`);
  });
  const api: DesktopApi = {
    request: request as DesktopApi["request"],
    listLibraries: vi.fn().mockResolvedValue([]),
    chooseLibrary: vi.fn().mockResolvedValue(null),
    scanLibrary: vi.fn(),
    searchAudio: vi.fn().mockResolvedValue([]),
    inspectSoundSeekerIndex: vi.fn().mockResolvedValue({ detected: false, libraries: [] }),
    toAssetUrl: (path) => path,
  };
  return {
    api, request, values,
    calls: (method: string) => request.mock.calls.filter(([called]) => called === method),
    hold(method: string) {
      const held = deferred<unknown>();
      holds.set(method, [...holds.get(method) ?? [], held]);
      return held;
    },
  };
}

async function flush() { await act(async () => { await vi.advanceTimersByTimeAsync(0); }); }
async function poll() { await act(async () => { await vi.advanceTimersByTimeAsync(3000); }); }
function status() { return screen.getByLabelText("搜索历史持久化状态"); }
function retry() { fireEvent.click(screen.getByRole("button", { name: "重试历史写入" })); }
function search(query: string) {
  fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: query } });
  fireEvent.submit(screen.getByRole("searchbox", { name: "搜索音效" }).closest("form")!);
}

describe("history persistence in the owned App workspace", () => {
  beforeEach(() => { vi.useFakeTimers(); localStorage.clear(); });
  afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks(); localStorage.clear(); });

  it("discovers durably queued history at startup without a search and becomes quiet after projection", async () => {
    const current = harness({ ...settled, pending: 2 });
    render(<App api={current.api} />);
    await flush();
    expect(status()).toHaveTextContent("2 条已持久化排队，等待写入历史（重启可恢复）");
    expect(status().closest("header")).toHaveAttribute("aria-label", "应用工具栏");
    expect(status()).not.toHaveTextContent(/已提交|已全部保存/);
    expect(current.calls("search")).toHaveLength(0);
    expect(vi.getTimerCount()).toBe(1);
    current.values.health = { ...health, searchHistory: { ...settled, committed: 6 } };
    await poll();
    expect(screen.queryByLabelText("搜索历史持久化状态")).not.toBeInTheDocument();
    expect(current.calls("health")).toHaveLength(2);
    expect(current.calls("search")).toHaveLength(0);
    expect(vi.getTimerCount()).toBe(1);
  });

  it("offers retry when pending projection fails and stays visible in the organizer", async () => {
    const current = harness({ ...settled, pending: 1 });
    render(<App api={current.api} />);
    await flush();
    current.values.health = { ...health, searchHistory: { ...settled, failed: 1 } };
    await poll();
    expect(status()).toHaveTextContent("1 条写入失败，已保留，可重试");
    expect(screen.getByRole("button", { name: "重试历史写入" })).toBeEnabled();
    fireEvent.click(screen.getByRole("button", { name: "素材管理" }));
    await flush();
    expect(status()).toBeVisible();
    expect(current.calls("search")).toHaveLength(0);
  });

  it("shows diagnostics instead of implying committed history even with zero outstanding counts", async () => {
    const current = harness({ ...settled, diagnostic: "journal unreadable" });
    render(<App api={current.api} />);
    await flush();
    expect(status()).toHaveTextContent("搜索历史诊断异常：journal unreadable");
    expect(status()).toHaveAttribute("role", "alert");
    expect(status()).not.toHaveTextContent(/已提交|已全部保存/);
    expect(screen.queryByRole("button", { name: "重试历史写入" })).not.toBeInTheDocument();
    current.values.health = { ...health, searchHistory: settled };
    await poll();
    expect(screen.queryByLabelText("搜索历史持久化状态")).not.toBeInTheDocument();
  });

  it("reports paused projection and closed admission without promising whole-app graceful close", async () => {
    const current = harness({ ...settled, pending: 1, admissionClosed: true, projectorRunning: false });
    render(<App api={current.api} />);
    await flush();
    expect(status()).toHaveTextContent("搜索历史暂不接受新记录");
    expect(status()).toHaveTextContent("历史写入器未运行");
    expect(status()).toHaveTextContent("重启可恢复");
    expect(status()).not.toHaveTextContent(/安全关闭|全部保存/);
  });

  it("retries retained failures once, ignores the RPC summary and refreshes owned health without searching", async () => {
    const current = harness({ ...settled, failed: 2 });
    const held = current.hold("retry_search_history");
    render(<App api={current.api} />);
    await flush();
    act(() => { retry(); retry(); });
    fireEvent.click(screen.getByRole("button", { name: "正在重试历史…" }));
    expect(screen.getByRole("button", { name: "正在重试历史…" })).toBeDisabled();
    expect(current.calls("retry_search_history")).toEqual([["retry_search_history", {}]]);
    current.values.health = { ...health, searchHistory: { ...settled, pending: 2 } };
    await act(async () => held.resolve(settled));
    expect(status()).toHaveTextContent("2 条已持久化排队");
    expect(current.calls("health")).toHaveLength(2);
    expect(current.calls("search")).toHaveLength(0);
    expect(vi.getTimerCount()).toBe(1);
    current.values.health = { ...health, searchHistory: settled };
    await poll();
    expect(screen.queryByLabelText("搜索历史持久化状态")).not.toBeInTheDocument();
  });

  it.each([null, "journal acknowledgment failed"])("restarts a stopped pending projector with diagnostic %s without rerunning search", async (diagnostic) => {
    const current = harness({ ...settled, pending: 2, projectorRunning: false, diagnostic });
    const held = current.hold("retry_search_history");
    render(<App api={current.api} />);
    await flush();
    expect(status()).toHaveTextContent("历史写入器未运行");
    expect(screen.getByRole("button", { name: "重试历史写入" })).toBeEnabled();
    act(() => { retry(); retry(); });
    expect(current.calls("retry_search_history")).toEqual([["retry_search_history", {}]]);
    expect(screen.getByRole("button", { name: "正在重试历史…" })).toBeDisabled();
    current.values.health = { ...health, searchHistory: { ...settled, pending: 2 } };
    await act(async () => held.resolve(settled));
    expect(status()).toHaveTextContent("2 条已持久化排队");
    expect(screen.queryByRole("button", { name: "重试历史写入" })).not.toBeInTheDocument();
    expect(current.calls("search")).toHaveLength(0);
    expect(current.calls("health")).toHaveLength(2);
    expect(vi.getTimerCount()).toBe(1);
    current.values.health = { ...health, searchHistory: settled };
    await poll();
    expect(screen.queryByLabelText("搜索历史持久化状态")).not.toBeInTheDocument();
  });

  it.each([
    { ...settled, failed: 1, admissionClosed: true },
    { ...settled, pending: 1, projectorRunning: false, admissionClosed: true, diagnostic: "projector stopped" },
  ])("does not offer an enabled retry while admission is closed: %j", async (summary) => {
    const current = harness(summary);
    render(<App api={current.api} />);
    await flush();
    expect(status()).toHaveTextContent("搜索历史暂不接受新记录");
    const button = screen.queryByRole("button", { name: "重试历史写入" });
    if (button) {
      expect(button).toBeDisabled();
      fireEvent.click(button);
    }
    expect(current.calls("retry_search_history")).toHaveLength(0);
    expect(current.calls("search")).toHaveLength(0);
  });

  it("clearly reports retry rejection rather than a new search failure and allows another retry", async () => {
    const current = harness({ ...settled, failed: 1 });
    const held = current.hold("retry_search_history");
    render(<App api={current.api} />);
    await flush();
    retry();
    await act(async () => held.reject(new Error("disk unavailable")));
    expect(status()).toHaveTextContent("搜索历史重试失败：disk unavailable");
    expect(status()).toHaveTextContent("未重新执行搜索");
    expect(screen.getByRole("button", { name: "重试历史写入" })).toBeEnabled();
    expect(current.calls("health")).toHaveLength(1);
    const next = current.hold("retry_search_history");
    retry();
    expect(status()).not.toHaveTextContent("disk unavailable");
    current.values.health = { ...health, searchHistory: settled };
    await act(async () => next.resolve(settled));
    expect(screen.queryByLabelText("搜索历史持久化状态")).not.toBeInTheDocument();
    expect(current.calls("search")).toHaveLength(0);
  });

  it("labels a post-retry refresh failure without inventing successful history persistence", async () => {
    const current = harness({ ...settled, failed: 1 });
    render(<App api={current.api} />);
    await flush();
    const held = current.hold("health");
    retry();
    await flush();
    await act(async () => held.reject(new Error("status unavailable")));
    expect(status()).toHaveTextContent("搜索历史状态刷新失败：status unavailable");
    expect(status()).not.toHaveTextContent("搜索历史重试失败");
    expect(status()).toHaveTextContent("未重新执行搜索");
    expect(screen.getByRole("button", { name: "重试历史写入" })).toBeEnabled();
    expect(current.calls("search")).toHaveLength(0);
  });

  it("updates only organizer history after commitment without resetting a concurrent collection draft or query", async () => {
    const current = harness({ ...settled, failed: 1 });
    const folder = { id: "history-folder", name: "Current folder", kind: "folder" as const, parent_id: null, description: "", position: 0, revision: 1 };
    current.values.organization = { ...emptyOrganization, collections: [folder], searchHistory: [failedEntry] };
    render(<App api={current.api} />);
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "素材管理" }));
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "打开 Current folder" }));
    fireEvent.change(screen.getByLabelText("集合名称"), { target: { value: "Unsaved folder edit" } });
    const query = screen.getByRole("searchbox", { name: "搜索音效", hidden: true });
    fireEvent.change(query, { target: { value: "Unsent query edit" } });
    const held = current.hold("organization");
    current.values.health = { ...health, searchHistory: settled };
    retry();
    await flush();
    expect(current.calls("organization")).toHaveLength(3);
    await poll();
    await poll();
    expect(current.calls("organization")).toHaveLength(3);
    await act(async () => held.resolve({ ...emptyOrganization, searchHistory: [{ ...failedEntry, historyState: "committed" }] }));
    const details = screen.getByText("搜索历史", { exact: true }).closest("details")!;
    details.open = true;
    expect(within(details).getByRole("button", { name: /retained history/ })).not.toHaveTextContent("写入失败");
    expect(screen.getByRole("button", { name: "打开 Current folder" })).toBeVisible();
    expect(screen.getByLabelText("集合名称")).toHaveValue("Unsaved folder edit");
    expect(query).toHaveValue("Unsent query edit");
    expect(current.calls("search")).toHaveLength(0);
  });

  it.each(["before", "after"] as const)("preserves the newest history when a manual organization refresh starts %s retry reconciliation", async (order) => {
    const current = harness({ ...settled, failed: 1 });
    current.values.organization = { ...emptyOrganization, searchHistory: [failedEntry] };
    render(<App api={current.api} />);
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "素材管理" }));
    await flush();
    const held = current.hold("organization");
    if (order === "before") {
      fireEvent.click(screen.getByRole("button", { name: "刷新记录" }));
      await flush();
    }
    current.values.health = { ...health, searchHistory: settled };
    current.values.organization = { ...emptyOrganization, searchHistory: [{ ...failedEntry, historyState: "committed" }] };
    retry();
    await flush();
    expect(current.calls("organization")).toHaveLength(order === "before" ? 4 : 3);
    if (order === "after") {
      fireEvent.click(screen.getByRole("button", { name: "刷新记录" }));
      await flush();
    }
    await act(async () => held.resolve({ ...emptyOrganization, searchHistory: [failedEntry] }));
    const details = screen.getByText("搜索历史", { exact: true }).closest("details")!;
    details.open = true;
    expect(within(details).getByRole("button", { name: /retained history/ })).not.toHaveTextContent("写入失败");
    expect(current.calls("search")).toHaveLength(0);
  });

  it("discards history reconciliation after navigation without reopening or searching", async () => {
    const current = harness({ ...settled, failed: 1 });
    render(<App api={current.api} />);
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "素材管理" }));
    await flush();
    const held = current.hold("organization");
    current.values.health = { ...health, searchHistory: settled };
    retry();
    await flush();
    expect(current.calls("organization")).toHaveLength(3);
    fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
    fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: "New navigation intent" } });
    const before = [...current.request.mock.calls];
    await act(async () => held.reject(new Error("hidden history failure")));
    expect(screen.getByRole("button", { name: "搜索工作台" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("searchbox", { name: "搜索音效" })).toHaveValue("New navigation intent");
    expect(screen.queryByText(/hidden history failure/)).not.toBeInTheDocument();
    expect(current.request.mock.calls).toEqual(before);
  });

  it.each(["replace", "unmount"] as const)("invalidates an owned history-only read on %s without new calls or stale publication", async (lifecycle) => {
    const current = harness({ ...settled, failed: 1 });
    const view = render(<App api={current.api} />);
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "素材管理" }));
    await flush();
    const held = current.hold("organization");
    current.values.health = { ...health, searchHistory: settled };
    retry();
    await flush();
    expect(current.calls("organization")).toHaveLength(3);
    const replacement = harness(settled);
    if (lifecycle === "replace") view.rerender(<App api={replacement.api} />);
    else view.unmount();
    await flush();
    const before = [...current.request.mock.calls];
    const after = [...replacement.request.mock.calls];
    await act(async () => held.resolve({ ...emptyOrganization, searchHistory: [failedEntry] }));
    expect(screen.queryByText("retained history")).not.toBeInTheDocument();
    expect(current.request.mock.calls).toEqual(before);
    expect(replacement.request.mock.calls).toEqual(after);
    expect(vi.getTimerCount()).toBe(lifecycle === "replace" ? 1 : 0);
  });

  it("keeps an organizer read failure distinct from mutation failure until a manual records refresh recovers", async () => {
    const current = harness({ ...settled, failed: 1 });
    render(<App api={current.api} />);
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "素材管理" }));
    await flush();
    const held = current.hold("organization");
    current.values.health = { ...health, searchHistory: settled };
    retry();
    await flush();
    expect(current.calls("organization")).toHaveLength(3);
    await act(async () => held.reject(new Error("organization unavailable")));
    expect(status()).toHaveTextContent("素材管理历史刷新失败：organization unavailable");
    expect(status()).not.toHaveTextContent("搜索历史重试失败");
    await poll();
    expect(status()).toHaveTextContent("organization unavailable");
    fireEvent.click(screen.getByRole("button", { name: "刷新记录" }));
    await flush();
    expect(screen.queryByLabelText("搜索历史持久化状态")).not.toBeInTheDocument();
    expect(current.calls("search")).toHaveLength(0);
  });

  it.each(["resolve", "reject"] as const)("discards old retry %s after API replacement without refreshing either API or releasing the new retry", async (outcome) => {
    const previous = harness({ ...settled, failed: 1 });
    const held = previous.hold("retry_search_history");
    const view = render(<App api={previous.api} />);
    await flush();
    retry();
    const replacement = harness({ ...settled, failed: 3 });
    const next = replacement.hold("retry_search_history");
    view.rerender(<App api={replacement.api} />);
    await flush();
    retry();
    const previousCalls = [...previous.request.mock.calls];
    const nextCalls = [...replacement.request.mock.calls];
    await act(async () => {
      if (outcome === "resolve") held.resolve(settled);
      else held.reject(new Error("obsolete retry failure"));
    });
    expect(previous.request.mock.calls).toEqual(previousCalls);
    expect(replacement.request.mock.calls).toEqual(nextCalls);
    expect(status()).toHaveTextContent("3 条写入失败");
    expect(status()).not.toHaveTextContent("obsolete retry failure");
    expect(screen.getByRole("button", { name: "正在重试历史…" })).toBeDisabled();
    await act(async () => next.reject(new Error("current retry failure")));
    expect(status()).toHaveTextContent("current retry failure");
  });

  it.each(["resolve", "reject"] as const)("discards retry %s after unmount without requests or timers", async (outcome) => {
    const current = harness({ ...settled, failed: 1 });
    const held = current.hold("retry_search_history");
    const view = render(<App api={current.api} />);
    await flush();
    retry();
    view.unmount();
    const calls = [...current.request.mock.calls];
    await act(async () => {
      if (outcome === "resolve") held.resolve(settled);
      else held.reject(new Error("unmounted retry failure"));
    });
    expect(current.request.mock.calls).toEqual(calls);
    expect(vi.getTimerCount()).toBe(0);
    expect(screen.queryByText(/unmounted retry failure/)).not.toBeInTheDocument();
  });

  it.each(["replace", "unmount"] as const)("invalidates an in-flight post-retry health refresh on %s", async (lifecycle) => {
    const current = harness({ ...settled, failed: 1 });
    const view = render(<App api={current.api} />);
    await flush();
    const held = current.hold("health");
    retry();
    await flush();
    const replacement = harness(settled);
    if (lifecycle === "replace") view.rerender(<App api={replacement.api} />);
    else view.unmount();
    await flush();
    const calls = [...current.request.mock.calls];
    const nextCalls = [...replacement.request.mock.calls];
    await act(async () => held.resolve({ ...health, searchHistory: { ...settled, failed: 99, diagnostic: "stale health" } }));
    expect(current.request.mock.calls).toEqual(calls);
    expect(replacement.request.mock.calls).toEqual(nextCalls);
    expect(screen.queryByLabelText("搜索历史持久化状态")).not.toBeInTheDocument();
  });

  it("does not expose old history or its retry against an API whose initial health is still pending", async () => {
    const previous = harness({ ...settled, failed: 1 });
    const view = render(<App api={previous.api} />);
    await flush();
    expect(status()).toBeVisible();
    const replacement = harness();
    const held = replacement.hold("health");
    view.rerender(<App api={replacement.api} />);
    await flush();
    expect(screen.queryByLabelText("搜索历史持久化状态")).not.toBeInTheDocument();
    await act(async () => held.resolve(health));
    expect(screen.queryByLabelText("搜索历史持久化状态")).not.toBeInTheDocument();
    expect(replacement.calls("retry_search_history")).toHaveLength(0);
  });

  it("discovers a receipt from a stale search response through health without publishing that response", async () => {
    const current = harness(settled);
    const cancellation = vi.fn().mockResolvedValue({ scope: "search", generation: 1, status: "committed" });
    current.api.scheduledRequest = <Result,>(method: string, params: Record<string, unknown>) => Object.assign(current.api.request!<Result>(method, params), { cancel: cancellation });
    render(<App api={current.api} />);
    await flush();
    const held = current.hold("search");
    search("obsolete query");
    await flush();
    search("current query");
    await flush();
    await act(async () => held.resolve({ ...response, warning: "obsolete warning", historyReceipt: pendingReceipt }));
    expect(cancellation).toHaveBeenCalledTimes(1);
    expect(screen.queryByLabelText("搜索历史持久化状态")).not.toBeInTheDocument();
    expect(screen.queryByText("obsolete warning")).not.toBeInTheDocument();
    expect(screen.getByRole("searchbox", { name: "搜索音效" })).toHaveValue("current query");
    current.values.health = { ...health, searchHistory: { ...settled, pending: 1 } };
    await poll();
    expect(status()).toHaveTextContent("1 条已持久化排队");
    expect(current.calls("search")).toHaveLength(2);
  });

  it("retains one retry and one owned polling cycle through StrictMode effect replay", async () => {
    const current = harness({ ...settled, failed: 1 });
    render(<StrictMode><App api={current.api} /></StrictMode>);
    await flush();
    retry();
    await flush();
    expect(current.calls("retry_search_history")).toEqual([["retry_search_history", {}]]);
    expect(current.calls("health")).toHaveLength(2);
    expect(screen.getByRole("button", { name: "重试历史写入" })).toBeEnabled();
    expect(vi.getTimerCount()).toBe(1);
  });

  it.each([undefined, settled])("keeps legacy or settled health quiet with no extra RPC or polling", async (summary) => {
    const current = harness(summary);
    render(<StrictMode><App api={current.api} /></StrictMode>);
    await flush();
    await poll();
    expect(screen.queryByLabelText("搜索历史持久化状态")).not.toBeInTheDocument();
    expect(current.calls("retry_search_history")).toHaveLength(0);
    expect(current.calls("search_history_status")).toHaveLength(0);
    expect(current.calls("health")).toHaveLength(2);
    expect(vi.getTimerCount()).toBe(1);
  });
});

describe("compact history status component and contracts", () => {
  const props = { retrying: false, retryError: null, onRetry: vi.fn() };

  it("keeps unknown receipt timestamps and absent diagnostics explicitly nullable", () => {
    expectTypeOf<NonNullable<SearchResponse["historyReceipt"]>>().toEqualTypeOf<{
      receiptId: string; state: "pending" | "committed" | "failed" | "unknown";
      durable: boolean; usedAt: string | null; error: string | null;
    }>();
    expectTypeOf<HistorySummary>().toEqualTypeOf<{
      version: 1; pending: number; failed: number; committed: number;
      admissionClosed: boolean; projectorRunning: boolean; diagnostic: string | null;
    }>();
  });

  it("stays empty for legacy summaries even with obsolete retry state", () => {
    const view = render(<HistoryPersistenceStatus {...props} retrying retryError="old retry failure" />);
    expect(view.container).toBeEmptyDOMElement();
  });

  it("shows pending projection, retained failure and diagnostics together without a committed claim", () => {
    render(<HistoryPersistenceStatus {...props} summary={{ ...settled, pending: 2, failed: 1, diagnostic: "projection blocked" }} />);
    expect(status()).toHaveAttribute("role", "alert");
    expect(status()).toHaveTextContent("2 条已持久化排队");
    expect(status()).toHaveTextContent("1 条写入失败，已保留，可重试");
    expect(status()).toHaveTextContent("搜索历史诊断异常：projection blocked");
    expect(status()).not.toHaveTextContent(/已提交|已全部保存/);
    fireEvent.click(screen.getByRole("button", { name: "重试历史写入" }));
    expect(props.onRetry).toHaveBeenCalledTimes(1);
  });

  it("quietly removes pending status after commitment even if the projector is idle", () => {
    const view = render(<HistoryPersistenceStatus {...props} summary={{ ...settled, pending: 1 }} />);
    expect(status()).toHaveAttribute("role", "status");
    view.rerender(<HistoryPersistenceStatus {...props} summary={{ ...settled, projectorRunning: false }} />);
    expect(view.container).toBeEmptyDOMElement();
  });

  it("reports closed admission even with no outstanding history", () => {
    render(<HistoryPersistenceStatus {...props} summary={{ ...settled, admissionClosed: true }} />);
    expect(status()).toHaveTextContent("搜索历史暂不接受新记录");
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("does not offer an unavailable retry action or invent committed state", () => {
    render(<HistoryPersistenceStatus {...props} onRetry={undefined} summary={{ ...settled, failed: 1 }} />);
    expect(status()).toHaveTextContent("写入失败");
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("offers retry for stopped pending work and removes it when admission closes", () => {
    const onRetry = vi.fn();
    const summary = { ...settled, pending: 1, projectorRunning: false, diagnostic: "journal acknowledgment failed" };
    const view = render(<HistoryPersistenceStatus {...props} onRetry={onRetry} summary={summary} />);
    const button = screen.getByRole("button", { name: "重试历史写入" });
    expect(button).toBeEnabled();
    fireEvent.click(button);
    expect(onRetry).toHaveBeenCalledTimes(1);
    view.rerender(<HistoryPersistenceStatus {...props} onRetry={onRetry} summary={{ ...summary, admissionClosed: true }} />);
    const blocked = screen.queryByRole("button", { name: "重试历史写入" });
    if (blocked) {
      expect(blocked).toBeDisabled();
      fireEvent.click(blocked);
    }
    expect(onRetry).toHaveBeenCalledTimes(1);
  });
});

describe("organizer history overlay labels", () => {
  it("labels pending and failed entries without claiming committed and preserves saved search options", async () => {
    const current = harness();
    const options = { query: "pending query", mode: "keyword", filters: {}, sort: "name" };
    const data: OrganizationSummary = { ...emptyOrganization, searchHistory: [
      { options, usedAt: "2026-09-08T01:00:00Z", historyState: "pending", receiptId: "pending-id" },
      { options: { ...options, query: "failed query" }, usedAt: "2026-09-08T01:00:01Z", historyState: "failed", receiptId: "failed-id" },
      { options: { ...options, query: "committed query" }, usedAt: "2026-09-08T01:00:02Z", historyState: "committed", receiptId: "committed-id" },
      { options: { ...options, query: "legacy query" }, usedAt: "2026-09-08T01:00:03Z" },
    ] };
    const onSearch = vi.fn();
    const props = { api: current.api, visible: true, data, libraries: [], selected: null, refreshVersion: 0, onChanged: vi.fn().mockResolvedValue(undefined), onSelect: vi.fn(), onSearch, onStudio: vi.fn() };
    const view = render(<Organizer {...props} />);
    const details = screen.getByText("搜索历史", { exact: true }).closest("details")!;
    details.open = true;
    const pending = within(details).getByRole("button", { name: /pending query/ });
    expect(pending).toHaveTextContent("已持久化排队 · 待写入历史");
    expect(within(details).getByRole("button", { name: /failed query/ })).toHaveTextContent("写入失败 · 已保留，可重试");
    expect(within(details).getByRole("button", { name: /committed query/ })).not.toHaveTextContent(/待写入|写入失败/);
    expect(within(details).getByRole("button", { name: /legacy query/ })).not.toHaveTextContent(/待写入|写入失败/);
    fireEvent.click(pending);
    expect(onSearch).toHaveBeenCalledExactlyOnceWith(options);
    view.rerender(<Organizer {...props} data={{ ...data, searchHistory: [{ ...data.searchHistory[0], historyState: "committed" }] }} />);
    expect(within(details).getByRole("button", { name: /pending query/ })).not.toHaveTextContent(/待写入|写入失败/);
  });
});

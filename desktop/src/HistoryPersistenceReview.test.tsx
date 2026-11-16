import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import type { Health, SearchHistorySummary, SearchResponse } from "./contracts";
import type { DesktopApi } from "./lib/backend";
import { emptyOrganization, type OrganizationSummary } from "./organization-model";

const settled: SearchHistorySummary = { version: 1, pending: 0, failed: 0, committed: 1, admissionClosed: false, projectorRunning: false, diagnostic: null };
const response: SearchResponse = { results: [], total: 0, hasMore: false, warning: null, elapsedMs: 1, totalIsExact: true };

function deferred() {
  let resolve!: (value: unknown) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<unknown>((accept, fail) => { resolve = accept; reject = fail; });
  return { promise, resolve, reject };
}

function fixture(summary: SearchHistorySummary) {
  const values: { health: Health; organization: OrganizationSummary } = {
    health: { files: 0, vectors: 0, dataRoot: "E:\\fixtures\\history-review", modelRoot: "E:\\fixtures\\models", freeBytes: 1000, searchHistory: summary },
    organization: { ...emptyOrganization },
  };
  const holds = new Map<string, ReturnType<typeof deferred>[]>();
  const request = vi.fn((method: string, _params?: Record<string, unknown>): Promise<unknown> => {
    if (method === "list_workspaces") return Promise.resolve({ workspaces: [], activeId: null });
    if (method === "search_result_facets") return Promise.resolve(null);
    const held = holds.get(method)?.shift();
    if (held) return held.promise;
    if (method === "health") return Promise.resolve(values.health);
    if (method === "organization") return Promise.resolve(values.organization);
    if (method === "jobs") return Promise.resolve([]);
    if (method === "facets") return Promise.resolve({ categories: [], history: [] });
    if (method === "retry_search_history") return Promise.resolve(settled);
    if (method === "search") return Promise.resolve(response);
    throw new Error(`Unexpected review RPC: ${method}`);
  });
  const api: DesktopApi = {
    request: request as DesktopApi["request"],
    listLibraries: vi.fn().mockResolvedValue([]),
    inspectSoundSeekerIndex: vi.fn().mockResolvedValue({ detected: false, libraries: [] }),
    chooseLibrary: vi.fn().mockResolvedValue(null),
    scanLibrary: vi.fn(),
    searchAudio: vi.fn().mockResolvedValue([]),
    toAssetUrl: (path) => path,
  };
  return {
    api, request, values,
    calls: (method: string) => request.mock.calls.filter(([called]) => called === method),
    summary(next: SearchHistorySummary) { values.health = { ...values.health, searchHistory: next }; },
    hold(method: string) {
      const held = deferred();
      holds.set(method, [...holds.get(method) ?? [], held]);
      return held;
    },
  };
}

async function flush() { await act(async () => { await vi.advanceTimersByTimeAsync(0); }); }
async function poll() { await act(async () => { await vi.advanceTimersByTimeAsync(3000); }); }
function status() { return screen.getByLabelText("搜索历史持久化状态"); }
function retry() { fireEvent.click(screen.getByRole("button", { name: "重试历史写入" })); }
function search() {
  const field = screen.getByRole("searchbox", { name: "搜索音效" });
  fireEvent.change(field, { target: { value: "history review query" } });
  fireEvent.submit(field.closest("form")!);
}

describe("independent history persistence review", () => {
  beforeEach(() => { vi.useFakeTimers(); localStorage.clear(); });
  afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks(); localStorage.clear(); });

  it("allows stopped pending resume without failures and waits for fresh health before ending retry", async () => {
    const current = fixture({ ...settled, pending: 1, diagnostic: "acknowledgment unavailable" });
    render(<App api={current.api} />);
    await flush();
    const held = current.hold("health");
    act(() => { retry(); retry(); });
    await flush();
    expect(current.calls("retry_search_history")).toEqual([["retry_search_history", {}]]);
    expect(status()).toHaveTextContent("1 条已持久化排队");
    const busy = screen.getByRole("button", { name: "正在重试历史…" });
    expect(busy).toBeDisabled();
    fireEvent.click(busy);
    expect(current.calls("retry_search_history")).toHaveLength(1);
    expect(status()).not.toHaveTextContent(/已提交|已全部保存|重试成功/);
    await act(async () => held.resolve({ ...current.values.health, searchHistory: settled }));
    expect(screen.queryByLabelText("搜索历史持久化状态")).not.toBeInTheDocument();
    expect(current.calls("search")).toHaveLength(0);
    expect(vi.getTimerCount()).toBe(1);
  });

  it.each([{ pending: 1, failed: 0 }, { pending: 0, failed: 1 }])("blocks retry when admission closes with %j", async (counts) => {
    const current = fixture({ ...settled, ...counts });
    render(<App api={current.api} />);
    await flush();
    expect(screen.getByRole("button", { name: "重试历史写入" })).toBeEnabled();
    current.summary({ ...settled, ...counts, admissionClosed: true });
    await poll();
    const button = screen.queryByRole("button", { name: "重试历史写入" });
    if (button) { expect(button).toBeDisabled(); fireEvent.click(button); }
    expect(status()).toHaveTextContent("搜索历史暂不接受新记录");
    expect(current.calls("retry_search_history")).toHaveLength(0);
  });

  it("discovers accepted history while its search response never arrives without extra polling or close hooks", async () => {
    const listeners = vi.spyOn(window, "addEventListener");
    const current = fixture(settled);
    const view = render(<App api={current.api} />);
    await flush();
    const held = current.hold("search");
    search();
    await flush();
    current.summary({ ...settled, pending: 1, projectorRunning: true });
    await poll();
    expect(status()).toHaveTextContent("1 条已持久化排队");
    expect(current.calls("search")).toHaveLength(1);
    expect(current.calls("health")).toHaveLength(2);
    expect(current.calls("search_history_status")).toHaveLength(0);
    expect(vi.getTimerCount()).toBe(1);
    expect(listeners.mock.calls.filter(([event]) => /unload|pagehide/.test(event))).toHaveLength(0);
    view.unmount();
    await act(async () => held.resolve(response));
    expect(vi.getTimerCount()).toBe(0);
  });

  it.each(["committed", "unknown"] as const)("does not replace global pending status with a %s search receipt", async (state) => {
    const current = fixture({ ...settled, pending: 2, projectorRunning: true });
    render(<App api={current.api} />);
    await flush();
    const held = current.hold("search");
    search();
    await act(async () => held.resolve({ ...response, historyReceipt: { receiptId: "review-receipt", state, durable: state === "committed", usedAt: null, error: null } }));
    expect(status()).toHaveTextContent("2 条已持久化排队");
    expect(status()).not.toHaveTextContent(/已提交|已全部保存|重试成功/);
    expect(current.calls("health")).toHaveLength(1);
  });

  it.each(["replace", "unmount"] as const)("discards stopped-pending resume rejection after %s", async (lifecycle) => {
    const current = fixture({ ...settled, pending: 1 });
    const held = current.hold("retry_search_history");
    const view = render(<App api={current.api} />);
    await flush();
    retry();
    const replacement = fixture(settled);
    if (lifecycle === "replace") view.rerender(<App api={replacement.api} />);
    else view.unmount();
    await flush();
    const before = [...current.request.mock.calls];
    const after = [...replacement.request.mock.calls];
    await act(async () => held.reject(new Error("obsolete resume error")));
    expect(current.request.mock.calls).toEqual(before);
    expect(replacement.request.mock.calls).toEqual(after);
    expect(screen.queryByText(/obsolete resume error/)).not.toBeInTheDocument();
    expect(vi.getTimerCount()).toBe(lifecycle === "replace" ? 1 : 0);
  });

  it("does not turn a facets-only failure after confirmed commitment into a history retry failure", async () => {
    const current = fixture({ ...settled, failed: 1 });
    render(<App api={current.api} />);
    await flush();
    current.summary(settled);
    const held = current.hold("facets");
    retry();
    await flush();
    expect(current.calls("health")).toHaveLength(2);
    expect(status()).not.toHaveTextContent("1 条写入失败");
    await act(async () => held.reject(new Error("facets unavailable")));
    expect(current.calls("retry_search_history")).toHaveLength(1);
    expect(current.calls("search")).toHaveLength(0);
    expect(screen.queryByText(/搜索历史重试失败.*facets unavailable/)).not.toBeInTheDocument();
  });

  it("clears a transient post-retry health error after a later owned health confirms no outstanding history", async () => {
    const current = fixture({ ...settled, failed: 1 });
    render(<App api={current.api} />);
    await flush();
    const held = current.hold("health");
    retry();
    await flush();
    await act(async () => held.reject(new Error("temporary health outage")));
    expect(status()).toHaveTextContent("temporary health outage");
    current.summary(settled);
    await poll();
    expect(current.calls("health")).toHaveLength(3);
    expect(current.calls("retry_search_history")).toHaveLength(1);
    expect(screen.queryByRole("button", { name: "重试历史写入" })).not.toBeInTheDocument();
    expect(screen.queryByLabelText("搜索历史持久化状态")).not.toBeInTheDocument();
  });

  it("reconciles visible failed organizer labels after retry and health confirm commitment", async () => {
    const current = fixture({ ...settled, failed: 1 });
    const entry: OrganizationSummary["searchHistory"][number] = {
      options: { query: "retained review query", mode: "keyword", sort: "relevance", filters: {} },
      usedAt: "2026-09-08T01:00:00Z", receiptId: "review-event", historyState: "failed",
    };
    current.values.organization = { ...emptyOrganization, searchHistory: [entry] };
    render(<App api={current.api} />);
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "素材管理" }));
    await flush();
    const details = screen.getByText("搜索历史", { exact: true }).closest("details")!;
    details.open = true;
    expect(within(details).getByRole("button", { name: /retained review query/ })).toHaveTextContent("写入失败");
    current.values.organization = { ...emptyOrganization, searchHistory: [{ ...entry, historyState: "committed" }] };
    current.summary(settled);
    retry();
    await flush();
    await poll();
    expect(screen.queryByLabelText("搜索历史持久化状态")).not.toBeInTheDocument();
    expect(current.calls("search")).toHaveLength(0);
    expect.soft(within(details).getByRole("button", { name: /retained review query/ })).not.toHaveTextContent("写入失败");
    fireEvent.click(screen.getByRole("button", { name: "刷新记录" }));
    await flush();
    expect(within(details).getByRole("button", { name: /retained review query/ })).not.toHaveTextContent("写入失败");
  });
});

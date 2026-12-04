import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import type { AudioFileRecord, Facets, Health, LibraryRecord, SearchResponse } from "./contracts";
import type { DesktopApi } from "./lib/backend";
import type { IndexJob } from "./status-controller";
import { emptyOrganization } from "./organization-model";

vi.mock("./MetadataEditor", () => ({ default: () => null }));
vi.mock("./WaveformPlayer", () => ({ default: ({ file, autoPlaySignal, stopSignal }: { file: AudioFileRecord; autoPlaySignal: number; stopSignal: number }) => <div data-testid="waveform-fixture" data-file={file.id} data-autoplay={autoPlaySignal} data-stop={stopSignal}><input aria-label="Fixture playback position" defaultValue="1.5" /></div> }));

const library: LibraryRecord = { id: "jobs", name: "Job fixtures", rootPath: "E:\\fixtures\\jobs", status: "ready", fileCount: 2, failedCount: 0 };
const health: Health = { files: 2, vectors: 2, dataRoot: "E:\\fixture-profile", modelRoot: "E:\\fixture-models", freeBytes: 1000 };
const facets: Facets = { categories: [{ catid: "DOORMetl", category: "DOORS", subcategory: "METAL", count: 2 }], history: [] };
const files: AudioFileRecord[] = [2, 1].map((id) => ({ id, libraryId: library.id, path: `E:\\fixtures\\${id}.wav`, fileName: `${id}.wav`, parentPath: "E:\\fixtures", extension: "wav", sizeBytes: 100, score: 1 }));
const response: SearchResponse = { results: files, sessionId: "retained-snapshot", total: 2, hasMore: false, elapsedMs: 1, totalIsExact: true, warning: null };

function job(state = "indexing"): IndexJob {
  return { id: "job-1", state, total: 2, completed: 0, failed: 0, current_path: "", error: "", library_name: library.name, library_root: library.rootPath,
    progress: { version: 1, runId: "run-1", stage: "metadata", catalogRevision: 0, indexPlanReady: false, discovered: 2, discoveryComplete: true,
      metadata: { total: 2, processed: 0, extracted: 0, empty: 0, unsupported: 0, failed: 0, reused: 0, description: 0, keywords: 0 },
      vectors: { total: 0, processed: 0, written: 0, reused: 0, failed: 0 }, ucs: { total: 0, processed: 0, written: 0, reused: 0, failed: 0 }, recentErrors: [], updatedAt: "fixture" } };
}
function deferred() {
  let resolve!: (value: unknown) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<unknown>((accept, fail) => { resolve = accept; reject = fail; });
  return { promise, resolve, reject };
}
function harness(initial = job()) {
  const values = { jobs: [initial], health, facets, libraries: [library] };
  const holds = new Map<string, ReturnType<typeof deferred>>();
  const request = vi.fn(async (method: string, _params?: Record<string, unknown>): Promise<unknown> => {
    if (method === "list_workspaces") return { workspaces: [], activeId: null };
    if (method === "search_result_facets") return null;
    const held = holds.get(method);
    if (held) { holds.delete(method); return held.promise; }
    if (method === "jobs") return structuredClone(values.jobs);
    if (method === "health") return values.health;
    if (method === "facets") return values.facets;
    if (method === "organization") return emptyOrganization;
    if (method === "search") return response;
    if (method === "preview") return { path: "E:\\fixtures\\preview.wav", duration: 2, peaks: [0, 0] };
    return null;
  });
  const api = { request, listLibraries: vi.fn(async () => values.libraries), inspectSoundSeekerIndex: vi.fn().mockResolvedValue({ detected: false, libraries: [] }), toAssetUrl: (path: string) => path } as unknown as DesktopApi;
  return { api, request, values, count: (method: string) => request.mock.calls.filter(([name]) => name === method).length, hold(method: string) { const held = deferred(); holds.set(method, held); return held; } };
}
const flush = async () => { await act(async () => {}); };
const advance = async () => { await act(async () => vi.advanceTimersByTimeAsync(3000)); };
const open = () => fireEvent.click(screen.getByRole("button", { name: "后台索引进度" }));

describe("job footer integration without search or playback mutation", () => {
  beforeEach(() => { vi.useFakeTimers(); localStorage.clear(); });
  afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks(); localStorage.clear(); });

  it("keeps the index stage in the footer and opens detailed counts in the management page", async () => {
    const current = harness();
    const view = render(<App api={current.api} />);
    await flush();
    const footer = screen.getByRole("contentinfo", { name: "索引状态栏" });
    const toggle = within(footer).getByRole("button", { name: "后台索引进度" });
    expect(toggle).not.toHaveAttribute("aria-expanded");
    expect(within(footer).getByLabelText("索引进度摘要")).toBeVisible();
    expect(within(footer).queryByLabelText("提取文件信息计数")).not.toBeInTheDocument();
    expect(within(footer).queryByLabelText("生成向量计数")).not.toBeInTheDocument();
    expect(screen.getByRole("region", { name: "试听播放器" })).not.toContainElement(footer);
    expect(view.container.querySelector("details.index-jobs")).toBeNull();
    await advance();
    expect(screen.getByRole("contentinfo", { name: "索引状态栏" })).toBe(footer);
    expect(current.api.listLibraries).toHaveBeenCalledTimes(1);
    expect(current.count("facets")).toBe(1);
    fireEvent.click(toggle);
    expect(screen.getByRole("region", { name: "后台索引任务" })).toBeVisible();
  });

  it("removes a confirmed library and refreshes workspace, status and search", async () => {
    const current = harness(job("paused"));
    const implementation = current.request.getMockImplementation()!;
    let removed = false;
    current.request.mockImplementation(async (method, params) => {
      if (method === "remove_library") {
        removed = true;
        current.values.libraries = [];
        current.values.jobs = [];
        return { removed: true, cleanupWarnings: [] };
      }
      if (removed && method === "search") return { ...response, results: [], total: 0 };
      return implementation(method, params);
    });
    render(<App api={current.api} />);
    await flush();
    open();
    const before = current.count("search");
    fireEvent.click(screen.getByRole("button", { name: "移除音效库 Job fixtures" }));
    expect(current.count("remove_library")).toBe(0);
    fireEvent.click(screen.getByRole("button", { name: "确认移除 Job fixtures" }));
    await flush();
    expect(current.request).toHaveBeenCalledWith("remove_library", { library_id: library.id });
    expect(current.count("list_workspaces")).toBeGreaterThan(1);
    expect(current.count("search")).toBeGreaterThan(before);
    expect(screen.queryByRole("button", { name: "移除音效库 Job fixtures" })).not.toBeInTheDocument();
  });

  it("does not overwrite a newer search when removal refresh finishes late", async () => {
    const current = harness(job("paused"));
    const implementation = current.request.getMockImplementation()!;
    current.request.mockImplementation(async (method, params) => method === "remove_library" ? { removed: true, cleanupWarnings: [] } : implementation(method, params));
    render(<App api={current.api} />);
    await flush();
    open();
    const held = current.hold("facets");
    fireEvent.click(screen.getByRole("button", { name: "移除音效库 Job fixtures" }));
    fireEvent.click(screen.getByRole("button", { name: "确认移除 Job fixtures" }));
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "返回搜索" }));
    fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: "new search" } });
    fireEvent.submit(screen.getByRole("form", { name: "搜索控制" }));
    await flush();
    const before = current.count("search");
    await act(async () => held.resolve(facets));
    await flush();
    expect(current.count("search")).toBe(before);
    expect(screen.getByRole("searchbox", { name: "搜索音效" })).toHaveValue("new search");
  });

  it("initial already-completed jobs wait for actual startup facets before showing refreshed completion", async () => {
    const current = harness(job("completed"));
    const held = current.hold("facets");
    render(<App api={current.api} />);
    await flush();
    expect(screen.getByLabelText("索引进度摘要")).toHaveTextContent("正在刷新素材库 / UCS 分类");
    expect(screen.getByLabelText("索引进度摘要")).not.toHaveTextContent("UCS 分类已更新");
    await act(async () => held.resolve(facets));
    expect(screen.getByLabelText("索引进度摘要")).toHaveTextContent("已完成 · UCS 分类已更新");
    expect(screen.getByRole("option", { name: "DOORMetl · METAL (2)" })).toBeInTheDocument();
    await advance();
    expect(current.count("facets")).toBe(1);
  });

  it("completion refresh preserves snapshot order, drafts, filters, selection, checks and player identity", async () => {
    const current = harness();
    render(<App api={current.api} />);
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "选择 1.wav" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "勾选 2.wav" }));
    fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: "unsubmitted draft" } });
    fireEvent.change(screen.getByRole("combobox", { name: "UCS 分类筛选" }), { target: { value: "DOORMetl" } });
    await flush();
    const player = screen.getByTestId("waveform-fixture");
    const attributes = [player.getAttribute("data-file"), player.getAttribute("data-autoplay"), player.getAttribute("data-stop")];
    fireEvent.change(screen.getByRole("textbox", { name: "Fixture playback position" }), { target: { value: "1.75" } });
    const order = screen.getAllByRole("button", { name: /^选择 [12]\.wav$/ });
    const searchCount = current.count("search");
    const previewCount = current.count("preview");
    const held = current.hold("facets");
    current.values.jobs[0].state = "completed";
    current.values.jobs[0].progress!.stage = "completed";
    current.values.jobs[0].progress!.catalogRevision = 1;
    current.values.jobs[0].progress!.metadata.failed = 1;
    current.values.libraries = [{ ...library, fileCount: 3 }];
    await advance();
    expect(screen.getByLabelText("索引进度摘要")).toHaveTextContent("已完成（部分失败） · 正在刷新");
    await act(async () => held.resolve({ ...facets, categories: [{ ...facets.categories[0], count: 3 }] }));
    expect(screen.getByRole("option", { name: "DOORMetl · METAL (3)" })).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "UCS 分类筛选" })).toHaveValue("DOORMetl");
    expect(screen.getByRole("searchbox", { name: "搜索音效" })).toHaveValue("unsubmitted draft");
    expect(screen.getAllByRole("button", { name: /^选择 [12]\.wav$/ })).toEqual(order);
    expect(screen.getByRole("button", { name: "选择 1.wav" })).toHaveClass("result-row--selected");
    expect(screen.getByRole("checkbox", { name: "勾选 2.wav" })).toBeChecked();
    expect(screen.getByTestId("waveform-fixture")).toBe(player);
    expect([player.getAttribute("data-file"), player.getAttribute("data-autoplay"), player.getAttribute("data-stop")]).toEqual(attributes);
    expect(screen.getByRole("textbox", { name: "Fixture playback position" })).toHaveValue("1.75");
    expect(current.count("search")).toBe(searchCount);
    expect(current.count("preview")).toBe(previewCount);
    expect(current.count("start_scan")).toBe(0);
  });

  it("starts only the selected library and refreshes status after the start request answers", async () => {
    const current = harness(job("completed"));
    current.values.libraries.push({ ...library, id: "second", name: "Second", rootPath: "E:\\fixtures\\second" });
    render(<App api={current.api} />);
    await flush();
    open();
    const held = current.hold("start_scan");
    const action = screen.getByRole("button", { name: "补齐信息 / 增量扫描 Second" });
    fireEvent.click(action);
    fireEvent.click(action);
    expect(current.request).toHaveBeenCalledWith("start_scan", { root: "E:\\fixtures\\second" });
    expect(current.count("start_scan")).toBe(1);
    expect(current.api.listLibraries).toHaveBeenCalledTimes(1);
    expect(action).toBeDisabled();
    await act(async () => held.resolve({ id: "second-job" }));
    expect(current.api.listLibraries).toHaveBeenCalledTimes(2);
    expect(current.count("search")).toBe(1);
    expect(action).toBeEnabled();
  });

  it("controls paused work through the existing RPC and waits for controller refresh", async () => {
    const current = harness(job("paused"));
    render(<App api={current.api} />);
    await flush();
    open();
    fireEvent.click(screen.getByRole("button", { name: "继续 / 重试 Job fixtures" }));
    await flush();
    expect(current.request).toHaveBeenCalledWith("control_job", { job_id: "job-1", action: "resume" });
    expect(current.api.listLibraries).toHaveBeenCalledTimes(2);
    expect(current.count("search")).toBe(1);
  });

  it("retains pending guards and failures when navigating away from index management", async () => {
    const current = harness(job("paused"));
    render(<App api={current.api} />);
    await flush();
    open();
    const held = current.hold("control_job");
    fireEvent.click(screen.getByRole("button", { name: "继续 / 重试 Job fixtures" }));
    fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
    open();
    expect(screen.getByRole("button", { name: "继续 / 重试 Job fixtures" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
    await act(async () => held.reject(new Error("fixture resume failure")));
    const footer = screen.getByRole("contentinfo", { name: "索引状态栏" });
    expect(within(footer).getByLabelText("索引进度摘要")).toHaveTextContent("fixture resume failure");
    open();
    expect(screen.getByRole("button", { name: "继续 / 重试 Job fixtures" })).toBeEnabled();
    expect(within(screen.getByRole("region", { name: "后台索引任务" })).getByRole("alert")).toHaveTextContent("fixture resume failure");
    expect(current.count("control_job")).toBe(1);
  });

  it("reports health poll failures in the collapsed footer and clears them on recovery without facet polling", async () => {
    const current = harness();
    render(<App api={current.api} />);
    await flush();
    const held = current.hold("health");
    await advance();
    await act(async () => held.reject(new Error("health temporarily unavailable")));
    expect(screen.getByRole("alert")).toHaveTextContent("health temporarily unavailable");
    expect(screen.getByLabelText("索引进度摘要")).toHaveTextContent("health temporarily unavailable");
    await advance();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(current.count("facets")).toBe(1);
  });

  it("retains a failed completion refresh and retries it without rescan or search", async () => {
    const current = harness();
    render(<App api={current.api} />);
    await flush();
    const held = current.hold("facets");
    current.values.jobs[0].state = "completed";
    await advance();
    await act(async () => held.reject(new Error("facets unavailable")));
    expect(screen.getByLabelText("索引进度摘要")).toHaveTextContent("facets unavailable");
    open();
    fireEvent.click(screen.getByRole("button", { name: "重试刷新状态" }));
    await flush();
    expect(within(screen.getByRole("contentinfo", { name: "索引状态栏" })).getByLabelText("索引进度摘要")).toHaveTextContent("UCS 分类已更新");
    expect(current.count("start_scan")).toBe(0);
    expect(current.count("search")).toBe(1);
  });

  it("does not refresh a replaced API or expose obsolete scan errors", async () => {
    const previous = harness(job("completed"));
    const view = render(<App api={previous.api} />);
    await flush();
    open();
    const held = previous.hold("start_scan");
    fireEvent.click(screen.getByRole("button", { name: "补齐信息 / 增量扫描 Job fixtures" }));
    const current = harness();
    view.rerender(<App api={current.api} />);
    await flush();
    await act(async () => held.reject(new Error("obsolete scan failure")));
    expect(screen.queryByText(/obsolete scan failure/)).not.toBeInTheDocument();
    expect(current.api.listLibraries).toHaveBeenCalledTimes(1);
    expect(previous.api.listLibraries).toHaveBeenCalledTimes(1);
  });
});

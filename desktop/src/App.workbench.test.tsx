import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import type { AudioFileRecord } from "./contracts";
import type { DesktopApi } from "./lib/backend";
import { emptyOrganization } from "./organization-model";

const playerRenders = vi.hoisted(() => [] as { fileId: number; path: string; signal: number }[]);
vi.mock("./WaveformPlayer", () => ({ default: ({ file, preview, autoPlaySignal = 0, placeholder }: { file: AudioFileRecord; preview: { path: string }; autoPlaySignal?: number; placeholder?: boolean }) => {
  if (placeholder) return null;
  playerRenders.push({ fileId: file.id, path: preview.path, signal: autoPlaySignal });
  return <div aria-label="测试播放器" data-file={file.id} data-path={preview.path} data-signal={autoPlaySignal} />;
} }));
vi.mock("./ReferencePicker", () => ({ default: ({ onPreviewPlay }: { onPreviewPlay: () => void }) => <button onClick={onPreviewPlay}>测试参考试听</button> }));
vi.mock("./Studio", () => ({ default: ({ onPreviewPlay }: { onPreviewPlay: () => void }) => <button onClick={onPreviewPlay}>测试分层试听</button> }));

const file = (id: number): AudioFileRecord => ({ id, libraryId: "library", path: `E:\\fixture-${id}.wav`, fileName: `fixture-${id}.wav`, extension: "wav", parentPath: "E:\\", sizeBytes: 12, score: .5 });
const preview = (id: number) => ({ path: `E:\\preview-${id}.wav`, peaks: [.2], durationMs: 1000 });
function deferred<Value>() {
  let resolve!: (value: Value) => void;
  const promise = new Promise<Value>((accept) => { resolve = accept; });
  return { promise, resolve };
}
function harness(intercept?: (method: string, params: Record<string, unknown>) => unknown) {
  let serial = 0;
  const request = vi.fn(async (method: string, params: Record<string, unknown> = {}) => {
    if (method === "list_workspaces") return { workspaces: [], activeId: null };
    if (method === "search_result_facets") return null;
    const override = intercept?.(method, params);
    if (override !== undefined) return override;
    if (method === "list_search_nodes") return null;
    if (method === "organization") return { ...emptyOrganization, tags: [{ tag: "metal", count: 3 }] };
    if (method === "jobs") return [];
    if (method === "facets") return { categories: [{ catid: "DOOR", category: "Doors", subcategory: "Door", count: 3 }], history: [] };
    if (method === "health") return { files: 3, vectors: 3, freeBytes: 0 };
    if (method === "preview") return preview(Number(params.file_id));
    if (method === "search") return { sessionId: `session-${++serial}`, results: [file(1), file(2), file(3)], total: 3, hasMore: false, elapsedMs: 1, totalIsExact: true };
    return null;
  });
  const api = { request, listLibraries: async () => [{ id: "library", name: "Fixtures", rootPath: "E:\\", fileCount: 3, failedCount: 0, status: "ready" }], inspectSoundSeekerIndex: async () => ({ detected: false, libraries: [] }), toAssetUrl: (path: string) => path, transferFiles: vi.fn().mockResolvedValue({ status: "cancelled" }) } as unknown as DesktopApi;
  return { api, searches: () => request.mock.calls.filter(([method]) => method === "search").map(([, params]) => params!), request };
}
async function ready() { await screen.findByRole("button", { name: "选择 fixture-1.wav" }); }
function signal() { return Number(screen.getByLabelText("测试播放器").getAttribute("data-signal")); }

describe("approved workbench slice", () => {
  beforeEach(() => { localStorage.clear(); playerRenders.length = 0; });
  it("auditions ordinary and repeated clicks without attaching the previous preview to a new file", async () => {
    render(<App api={harness().api} />);
    await ready();
    fireEvent.click(screen.getByRole("button", { name: "选择 fixture-1.wav" }));
    await screen.findByLabelText("测试播放器");
    expect(signal()).toBeGreaterThan(0);
    const firstSignal = signal();
    fireEvent.click(screen.getByRole("button", { name: "选择 fixture-1.wav" }));
    expect(signal()).toBeGreaterThan(firstSignal);
    fireEvent.click(screen.getByRole("button", { name: "选择 fixture-2.wav" }));
    await waitFor(() => expect(screen.getByLabelText("测试播放器")).toHaveAttribute("data-path", preview(2).path));
    expect(playerRenders.every((entry) => entry.path === preview(entry.fileId).path)).toBe(true);
  });
  it("keeps modifier, checkbox, and drag selection silent while retaining native transfer", async () => {
    const backend = harness();
    render(<App api={backend.api} />);
    await ready();
    fireEvent.click(screen.getByRole("button", { name: "选择 fixture-1.wav" }));
    await screen.findByLabelText("测试播放器");
    const firstSignal = signal();
    fireEvent.click(screen.getByRole("button", { name: "选择 fixture-2.wav" }), { ctrlKey: true });
    expect(screen.getByRole("checkbox", { name: "勾选 fixture-2.wav" })).toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "选择 fixture-3.wav" }), { shiftKey: true });
    expect(screen.getByRole("checkbox", { name: "勾选 fixture-3.wav" })).toBeChecked();
    fireEvent.click(screen.getByRole("checkbox", { name: "勾选 fixture-1.wav" }));
    const row = screen.getByRole("button", { name: "选择 fixture-2.wav" });
    fireEvent.dragStart(row);
    fireEvent.click(row);
    expect(signal()).toBe(firstSignal);
    expect(backend.api.transferFiles).toHaveBeenCalledWith([2, 3, 1], false);
  });
  it("invalidates pending auditions on API replacement and unmount", async () => {
    const pending = deferred<ReturnType<typeof preview>>();
    const backend = harness((method) => method === "preview" ? pending.promise : undefined);
    const app = render(<App api={backend.api} />);
    await ready();
    fireEvent.click(screen.getByRole("button", { name: "选择 fixture-1.wav" }));
    app.rerender(<App api={harness().api} />);
    await act(async () => pending.resolve(preview(1)));
    expect(screen.queryByLabelText("测试播放器")).toBeNull();
    app.unmount();
    expect(playerRenders).toHaveLength(0);
  });
  it.each(["参考", "分层"])("does not replay a pending source after %s takes transport ownership", async (kind) => {
    const pending = deferred<ReturnType<typeof preview>>();
    render(<App api={harness((method) => method === "preview" ? pending.promise : undefined).api} />);
    await ready();
    fireEvent.click(screen.getByRole("button", { name: "选择 fixture-1.wav" }));
    if (kind === "分层") fireEvent.click(screen.getByRole("button", { name: "效果与分层" }));
    fireEvent.click(screen.getByRole("button", { name: `测试${kind}试听` }));
    await act(async () => pending.resolve(preview(1)));
    expect(signal()).toBe(0);
    if (kind === "分层") fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
    fireEvent.click(screen.getByRole("button", { name: "选择 fixture-1.wav" }));
    expect(signal()).toBeGreaterThan(0);
  });
  it("ignores a superseded source reply even when it completes after the current audition", async () => {
    const pending = deferred<ReturnType<typeof preview>>();
    render(<App api={harness((method, params) => method === "preview" && params.file_id === 1 ? pending.promise : undefined).api} />);
    await ready();
    fireEvent.click(screen.getByRole("button", { name: "选择 fixture-1.wav" }));
    fireEvent.click(screen.getByRole("button", { name: "选择 fixture-2.wav" }));
    await screen.findByLabelText("测试播放器");
    const currentSignal = signal();
    await act(async () => pending.resolve(preview(1)));
    expect(screen.getByLabelText("测试播放器")).toHaveAttribute("data-file", "2");
    expect(signal()).toBe(currentSignal);
    expect(playerRenders.every((entry) => entry.fileId === 2 && entry.path === preview(2).path)).toBe(true);
  });
  it("always submits a new all-library root, clearing scope and sort even for repeated text", async () => {
    const backend = harness();
    render(<App api={backend.api} />);
    await ready();
    fireEvent.change(screen.getByLabelText("素材库筛选"), { target: { value: "library" } });
    fireEvent.change(screen.getByLabelText("UCS 分类筛选"), { target: { value: "DOOR" } });
    fireEvent.click(screen.getByLabelText("仅收藏"));
    fireEvent.click(screen.getByLabelText("在当前全部结果内搜索"));
    fireEvent.change(screen.getByLabelText("结果排序"), { target: { value: "random" } });
    fireEvent.change(screen.getByLabelText("格式筛选"), { target: { value: "wav" } });
    fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: "metal" } });
    fireEvent.submit(screen.getByRole("form", { name: "搜索控制" }));
    await waitFor(() => expect(backend.searches()).toHaveLength(2));
    expect(backend.searches()[1]).toMatchObject({ query: "metal", filters: {}, sort: "relevance" });
    expect(backend.searches()[1]).not.toHaveProperty("within_session");
    expect(backend.searches()[1]).not.toHaveProperty("within_tree_node_id");
    expect(screen.getByLabelText("素材库筛选")).toHaveValue("");
    expect(screen.getByLabelText("UCS 分类筛选")).toHaveValue("");
    expect(screen.getByLabelText("格式筛选")).toHaveValue("");
    expect(screen.getByLabelText("仅收藏")).not.toBeChecked();
    expect(screen.getByLabelText("在当前全部结果内搜索")).not.toBeChecked();
    expect(screen.getByLabelText("结果排序")).toHaveValue("relevance");
    await waitFor(() => expect(screen.getByRole("button", { name: "搜索" })).toBeEnabled());
    fireEvent.submit(screen.getByRole("form", { name: "搜索控制" }));
    await waitFor(() => expect(backend.searches()).toHaveLength(3));
    expect(backend.searches()[2]).toMatchObject({ query: "metal", filters: {}, sort: "relevance" });
    expect(backend.searches()[2]).not.toHaveProperty("session_id");
  });
  it("retains explicit refinement independently of top search", async () => {
    const backend = harness();
    render(<App api={backend.api} />);
    await ready();
    fireEvent.click(screen.getByLabelText("在当前全部结果内搜索"));
    fireEvent.change(screen.getByLabelText("结果排序"), { target: { value: "name" } });
    fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: "door" } });
    fireEvent.click(screen.getByRole("button", { name: "应用筛选 / 结果内搜索" }));
    await waitFor(() => expect(backend.searches()).toHaveLength(2));
    expect(backend.searches()[1]).toMatchObject({ query: "door", sort: "name", within_session: "session-1" });
  });

  it.each(["路径", "音效库", "全部资源"])("%s browsing clears stale category, query, technical filters and parent scope", async (target) => {
    const backend = harness();
    render(<App api={backend.api} />);
    await ready();
    fireEvent.change(screen.getByLabelText("UCS 分类筛选"), { target: { value: "DOOR" } });
    fireEvent.click(screen.getByLabelText("仅收藏"));
    fireEvent.click(screen.getByLabelText("在当前全部结果内搜索"));
    fireEvent.change(screen.getByLabelText("格式筛选"), { target: { value: "mp3" } });
    fireEvent.change(screen.getByLabelText("最短时长"), { target: { value: "99" } });
    fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: "old query" } });
    if (target === "全部资源") fireEvent.click(screen.getByRole("button", { name: "全部资源" }));
    else {
      fireEvent.click(screen.getByRole("tab", { name: target }));
      fireEvent.click(screen.getByRole("button", { name: target === "路径" ? "选择目录 Fixtures" : /Fixtures\s*3/ }));
    }
    await waitFor(() => expect(backend.searches()).toHaveLength(2));
    const submitted = backend.searches()[1];
    expect(submitted.query).toBe("");
    expect(submitted.filters).toEqual(target === "路径" ? { libraryId: "library", pathPrefix: "E:\\" } : target === "音效库" ? { libraryId: "library" } : { libraryId: "", ucs: "", playlistId: "", favorite: false, tag: "" });
    expect(submitted).not.toHaveProperty("within_session");
    expect(submitted).not.toHaveProperty("within_tree_node_id");
    expect(screen.getByLabelText("UCS 分类筛选")).toHaveValue("");
    expect(screen.getByLabelText("格式筛选")).toHaveValue("");
    expect(screen.getByLabelText("最短时长")).toHaveValue(null);
    expect(screen.getByLabelText("仅收藏")).not.toBeChecked();
    expect(screen.getByLabelText("在当前全部结果内搜索")).not.toBeChecked();
  });

  it("a path click exits audio similarity instead of carrying the selected reference", async () => {
    const backend = harness();
    render(<App api={backend.api} />);
    await ready();
    fireEvent.click(screen.getByRole("button", { name: "选择 fixture-1.wav" }));
    fireEvent.click(screen.getByRole("button", { name: "相似音效" }));
    await waitFor(() => expect(backend.searches()).toHaveLength(2));
    fireEvent.click(screen.getByRole("tab", { name: "路径" }));
    fireEvent.click(screen.getByRole("button", { name: "选择目录 Fixtures" }));
    await waitFor(() => expect(backend.searches()).toHaveLength(3));
    expect(backend.searches()[2]).toMatchObject({ mode: "hybrid", query: "", filters: { libraryId: "library", pathPrefix: "E:\\" } });
    expect(backend.searches()[2].reference_id).toBeUndefined();
    expect(backend.searches()[2]).not.toHaveProperty("external_reference");
    expect(backend.searches()[2]).not.toHaveProperty("within_session");
  });
  it("seeds a fresh text lane with cleared drafts when leaving a pinned similarity lane", async () => {
    const backend = harness();
    render(<App api={backend.api} />);
    await ready();
    fireEvent.click(screen.getByRole("button", { name: "选择 fixture-1.wav" }));
    fireEvent.click(screen.getByRole("button", { name: "相似音效" }));
    await waitFor(() => expect(backend.searches()).toHaveLength(2));
    await waitFor(() => expect(screen.getByRole("button", { name: "搜索" })).toBeEnabled());
    fireEvent.click(screen.getByRole("button", { name: "固定结果栏 相似 · fixture-1.wav" }));
    fireEvent.change(screen.getByLabelText("素材库筛选"), { target: { value: "library" } });
    fireEvent.change(screen.getByLabelText("结果排序"), { target: { value: "duration" } });
    fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: "new root" } });
    fireEvent.submit(screen.getByRole("form", { name: "搜索控制" }));
    await waitFor(() => expect(backend.searches()).toHaveLength(3));
    expect(backend.searches()[2]).toMatchObject({ query: "new root", filters: {}, sort: "relevance", mode: "hybrid" });
    expect(screen.getByLabelText("素材库筛选")).toHaveValue("");
    expect(screen.getByLabelText("结果排序")).toHaveValue("relevance");
    expect(screen.getByRole("button", { name: "关闭结果栏 相似 · fixture-1.wav" })).toBeDisabled();
    expect(within(screen.getByRole("group", { name: "结果栏 相似 · fixture-1.wav" })).getByRole("button", { name: "选择 fixture-1.wav" })).toBeInTheDocument();
  });
  it("does not let an invalid discarded extra-filter draft block the top form", async () => {
    render(<App api={harness().api} />);
    await ready();
    fireEvent.change(screen.getByLabelText("最短时长"), { target: { value: "-1" } });
    expect(screen.getByRole("form", { name: "搜索控制" })).toHaveAttribute("novalidate");
  });
  it("keeps history and refinement visible while separating batch management from result rows", async () => {
    const { container } = render(<App api={harness().api} />);
    await ready();
    const refinement = screen.getByRole("region", { name: "结果筛选" });
    expect(refinement).toBeVisible();
    expect(refinement).toContainElement(screen.getByLabelText("结果排序"));
    expect(refinement).not.toContainElement(screen.getByLabelText("批量查询内容"));
    expect(within(screen.getByRole("complementary", { name: "素材导航" })).getByRole("region", { name: "搜索记录" })).toBeVisible();
    const results = screen.getByRole("region", { name: "搜索结果" });
    expect(results).toContainElement(screen.getByRole("navigation", { name: "当前搜索路径" }));
    expect(container.querySelector(".workspace > .search-workflow")).toBeNull();
    expect(container.querySelector(".content-grid")).not.toContainElement(screen.getByRole("form", { name: "搜索控制" }));
    expect(container.querySelector(".app-frame")).toContainElement(screen.getByRole("region", { name: "试听播放器" }));
    expect(container.querySelectorAll("img")).toHaveLength(0);
  });
});

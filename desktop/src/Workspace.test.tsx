import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { renderWithHistory as render } from "./test/render-with-history";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import type { DesktopApi } from "./lib/backend";
import { createProject } from "./studio-model";

function makeApi(paginated = false) {
  const savedProject = { id: "project-1", revision: 1, project: createProject() };
  const result = { id: 1, libraryId: "library", path: "E:\\SFX\\door.wav", fileName: "door.wav", parentPath: "E:\\SFX", extension: "wav", sizeBytes: 100, score: .4, ucsCatid: "DOORMetl", ucsCategory: "DOORS", ucsSubcategory: "METAL" };
  let collections: Record<string, unknown>[] = [];
  let playlistMembers: typeof result[] = [];
  let savedSearches: Record<string, unknown>[] = [];
  const request = vi.fn(async (method: string, params?: Record<string, unknown>) => {
    if (method === "list_workspaces") return { workspaces: [], activeId: null };
    if (method === "search_result_facets") return null;
    if (method === "organization") return { collections, tags: [], savedSearches, searchHistory: [], recent: [], favoriteLibraries: [] };
    if (method === "save_search") { savedSearches = [params!]; return params; }
    if (method === "save_collection") { const collection = { id: "list-1", revision: 1, position: 0, itemCount: 0, ...params }; collections = [collection]; return collection; }
    if (method === "edit_playlist") { playlistMembers = [result]; collections = collections.map((item) => ({ ...item, revision: 2, itemCount: 1 })); return collections[0]; }
    if (method === "playlist_items") return { collection: collections[0], items: playlistMembers, total: playlistMembers.length, hasMore: false };
    if (method === "detail") return { ...result, tags: [], favoriteNote: "" };
    if (method === "batch_annotate") return { changed: 1 };
    if (method === "list_projects") return [{ id: savedProject.id, name: savedProject.project.name, revision: savedProject.revision }];
    if (method === "load_project") return savedProject;
    if (method === "effect_presets") return [];
    if (method === "render_history") return [{ id: "render-done", project_id: "project-1", state: "completed", result: { previewPath: "E:\\rendered.wav", outputs: [] } }];
    if (method === "save_project") return { id: "project-1", revision: Number(params?.expected_revision || 0) + 1, project: params?.project };
    if (method === "render_project") return { jobId: "render-1", state: "running" };
    if (method === "health") return { files: 10, vectors: 9, dataRoot: "E:\\data", modelRoot: "E:\\models", freeBytes: 10000 };
    if (method === "facets") return { categories: [{ catid: "DOORMetl", category: "DOORS", subcategory: "METAL", count: 2 }], history: [] };
    if (method === "jobs") return [];
    if (method === "browse_paths") return { parentPath: "E:\\SFX", nodes: [{ path: "E:\\SFX\\Doors", name: "Doors", count: 2, hasChildren: false }] };
    if (method === "search") return { results: [result], total: paginated ? 201 : 1, hasMore: paginated && !params?.offset, warning: null, elapsedMs: 20, totalIsExact: true, sessionId: "snapshot-1", withinResults: Boolean(params?.within_session), scopeTotal: params?.within_session ? 201 : null };
    if (method === "preview") return { path: "E:\\cache\\preview.wav", duration: 2, peaks: [.2, .4, .1], fileId: 1, sourceIdentity: "fixture-source" };
    if (method === "annotate") return { ...result, favorite: true };
    if (method === "export") return { count: 1 };
    return {};
  });
  const api: DesktopApi = {
    request: request as DesktopApi["request"],
    chooseLibrary: vi.fn().mockResolvedValue("E:\\New SFX"),
    listLibraries: vi.fn().mockResolvedValue([{ id: "library", name: "My SFX", rootPath: "E:\\SFX", fileCount: 10, failedCount: 0, status: "ready" }]),
    inspectSoundSeekerIndex: vi.fn().mockResolvedValue({ detected: false, libraries: [] }),
    scanLibrary: vi.fn(), searchAudio: vi.fn(), toAssetUrl: (path) => "asset:" + path,
    chooseExport: vi.fn().mockResolvedValue("E:\\Export"),
    transferFiles: vi.fn().mockResolvedValue({ status: "copied", effect: 1 }),
  };
  return { api, request };
}

describe("connected personal workspace", () => {
  beforeEach(() => { localStorage.clear(); vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {}); });
  afterEach(() => { localStorage.clear(); vi.restoreAllMocks(); });
  it.each(["cancelled", "not_started"] as const)("does not record an unsuccessful %s file transfer", async (status) => {
    const { api, request } = makeApi();
    api.transferFiles = vi.fn().mockResolvedValue({ status, effect: 0 });
    const user = userEvent.setup();
    render(<App api={api} />);
    await user.click(await screen.findByRole("button", { name: "选择 door.wav" }));
    await user.click(screen.getByRole("button", { name: "复制文件" }));
    await waitFor(() => expect(api.transferFiles).toHaveBeenCalled());
    expect(request.mock.calls.filter(([method]) => method === "record_interaction")).toHaveLength(0);
    expect(screen.queryByText("已复制文件，可在资源管理器粘贴")).not.toBeInTheDocument();
  });
  it("prevents concurrent row drags and records only an accepted native drop", async () => {
    const { api, request } = makeApi();
    let complete: (result: { status: "dropped"; effect: number }) => void = () => {};
    api.transferFiles = vi.fn().mockImplementation(() => new Promise((resolve) => { complete = resolve; }));
    render(<App api={api} />);
    const row = await screen.findByRole("button", { name: "选择 door.wav" });
    fireEvent.dragStart(row);
    fireEvent.dragStart(row);
    expect(api.transferFiles).toHaveBeenCalledTimes(1);
    complete({ status: "dropped", effect: 1 });
    await waitFor(() => expect(request).toHaveBeenCalledWith("record_interaction", { file_ids: [1], action: "drag" }));
  });
  it("opens a folder independently and allows explicit refinement inside that new folder", async () => {
    const { api, request } = makeApi();
    const user = userEvent.setup();
    render(<App api={api} />);
    await screen.findByRole("button", { name: "选择 door.wav" });
    await user.type(screen.getByRole("searchbox", { name: "搜索音效" }), "wood");
    await user.click(screen.getByLabelText("在当前全部结果内搜索"));
    await user.click(screen.getByRole("tab", { name: "路径" }));
    await user.click(screen.getByRole("button", { name: "展开 My SFX" }));
    await user.click(await screen.findByRole("button", { name: "选择目录 Doors" }));
    await waitFor(() => expect(request.mock.calls.filter(([method]) => method === "search").at(-1)?.[1]).toEqual(expect.objectContaining({ query: "", filters: { libraryId: "library", pathPrefix: "E:\\SFX\\Doors" } })));
    expect(request.mock.calls.filter(([method]) => method === "search").at(-1)?.[1]).not.toHaveProperty("within_session");
    expect(screen.getByLabelText("在当前全部结果内搜索")).not.toBeChecked();
    await user.type(screen.getByRole("searchbox", { name: "搜索音效" }), "wood");
    await user.click(screen.getByLabelText("在当前全部结果内搜索"));
    await user.click(screen.getByRole("button", { name: "应用筛选 / 结果内搜索" }));
    await waitFor(() => expect(request.mock.calls.filter(([method]) => method === "search").at(-1)?.[1]).toEqual(expect.objectContaining({ query: "wood", within_session: "snapshot-1", filters: expect.objectContaining({ libraryId: "library", pathPrefix: "E:\\SFX\\Doors" }) })));
    expect(screen.getByLabelText("在当前全部结果内搜索")).toBeChecked();
    await user.selectOptions(screen.getByLabelText("素材库筛选"), "");
    await user.click(screen.getByRole("button", { name: "搜索" }));
    await waitFor(() => expect(request.mock.calls.filter(([method]) => method === "search").at(-1)?.[1]?.filters).not.toHaveProperty("pathPrefix"));
    await user.click(screen.getByRole("button", { name: "全部资源" }));
    await waitFor(() => expect(request.mock.calls.filter(([method]) => method === "search").at(-1)?.[1]).not.toHaveProperty("within_session"));
    expect(screen.getByLabelText("在当前全部结果内搜索")).not.toBeChecked();
    expect(request.mock.calls.filter(([method]) => method === "search").at(-1)?.[1]?.filters).not.toHaveProperty("pathPrefix");
  });
  it("gives effects a dedicated workspace while preserving the player and browsed results", async () => {
    const { api } = makeApi();
    const user = userEvent.setup();
    render(<App api={api} />);
    await user.click(await screen.findByRole("button", { name: "效果与分层" }));
    expect(screen.queryByRole("region", { name: "搜索结果" })).not.toBeInTheDocument();
    expect(screen.getByRole("region", { name: "试听播放器" })).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
    fireEvent.click(screen.getByRole("tab", { name: "音效库" }));
    fireEvent.click(await screen.findByRole("button", { name: /My SFX/ }));
    await waitFor(() => expect(screen.getByRole("region", { name: "搜索结果" })).toBeVisible());
    fireEvent.click(screen.getByRole("button", { name: "效果与分层" }));
    expect(screen.getByRole("region", { name: "效果与分层" })).toBeVisible();
  });
  it("hands playback between the inline rack and waveform without disabling source gestures", async () => {
    const pause = vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
    vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue();
    const { api } = makeApi();
    const user = userEvent.setup();
    render(<App api={api} />);
    await user.click(await screen.findByRole("button", { name: "选择 door.wav" }));
    const source = await screen.findByLabelText("音频预览");
    await user.click(screen.getByRole("button", { name: "效果与分层" }));
    const rendered = await screen.findByLabelText("分层渲染试听");
    pause.mockClear();
    fireEvent.play(rendered);
    await waitFor(() => expect(pause.mock.instances).toContain(source));
    pause.mockClear();
    await user.click(within(screen.getByRole("region", { name: "试听播放器" })).getByRole("button", { name: "播放" }));
    await waitFor(() => expect(pause.mock.instances).toContain(rendered));
  });
  it("pages the executed snapshot despite unsent query and sort changes", async () => {
    const { api, request } = makeApi(true);
    const user = userEvent.setup();
    render(<App api={api} />);
    await screen.findByRole("button", { name: "选择 door.wav" });
    await user.selectOptions(screen.getByLabelText("结果排序"), "random");
    await user.type(screen.getByRole("searchbox", { name: "搜索音效" }), "door");
    await user.click(screen.getByRole("button", { name: "应用筛选 / 结果内搜索" }));
    await waitFor(() => expect(request).toHaveBeenCalledWith("search", expect.objectContaining({ sort: "random", query: "door" })));
    await user.clear(screen.getByRole("searchbox", { name: "搜索音效" }));
    await user.type(screen.getByRole("searchbox", { name: "搜索音效" }), "unsent wind");
    await user.selectOptions(screen.getByLabelText("结果排序"), "duration");
    await user.click(screen.getByRole("button", { name: "下一页" }));
    await waitFor(() => expect(request.mock.calls.filter(([method]) => method === "search").at(-1)?.[1]).toEqual({ session_id: "snapshot-1", offset: 200, limit: 200 }));
    await user.click(screen.getByRole("button", { name: "上一页" }));
    await waitFor(() => expect(request.mock.calls.filter(([method]) => method === "search").at(-1)?.[1]).toEqual({ session_id: "snapshot-1", offset: 0, limit: 200 }));
  });

  it("refines the entire snapshot and prevents saving a scope-free substitute", async () => {
    const { api, request } = makeApi(true);
    const user = userEvent.setup();
    render(<App api={api} />);
    await screen.findByRole("button", { name: "选择 door.wav" });
    await user.click(screen.getByLabelText("在当前全部结果内搜索"));
    await user.type(screen.getByRole("searchbox", { name: "搜索音效" }), "metal");
    await user.click(screen.getByRole("button", { name: "应用筛选 / 结果内搜索" }));
    await waitFor(() => expect(request).toHaveBeenCalledWith("search", expect.objectContaining({ within_session: "snapshot-1", query: "metal" })));
    expect(await screen.findByText(/结果内搜索：上次全部 201 条/)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "素材管理" }));
    await user.type(screen.getByLabelText("保存搜索名称"), "不能丢范围");
    expect(screen.getByRole("button", { name: "保存本次搜索" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "搜索工作台" }));
    await user.click(screen.getByLabelText("在当前全部结果内搜索"));
    await user.click(screen.getByRole("button", { name: "搜索" }));
    await waitFor(() => expect(request.mock.calls.filter(([method]) => method === "search").at(-1)?.[1]?.within_session).toBeUndefined());
    await user.click(screen.getByRole("button", { name: "素材管理" }));
    expect(screen.getByRole("button", { name: "保存本次搜索" })).toBeEnabled();
  });

  it("keeps the selected result scope when requesting similar audio", async () => {
    const { api, request } = makeApi();
    const user = userEvent.setup();
    render(<App api={api} />);
    await user.click(await screen.findByRole("button", { name: "选择 door.wav" }));
    await user.click(screen.getByLabelText("在当前全部结果内搜索"));
    await user.click(screen.getByRole("button", { name: "相似音效" }));
    await waitFor(() => expect(request).toHaveBeenCalledWith("search", expect.objectContaining({ mode: "audio", reference_id: 1, within_session: "snapshot-1" })));
    expect(screen.getByLabelText("在当前全部结果内搜索")).toBeChecked();
  });

  it("creates a playlist, adds a search result and edits tags without touching source files", async () => {
    const { api, request } = makeApi();
    const user = userEvent.setup();
    render(<App api={api} />);
    await user.click(await screen.findByRole("button", { name: "素材管理" }));
    await user.click(await screen.findByRole("button", { name: "新建播放列表" }));
    await user.type(screen.getByLabelText("集合名称"), "打击候选");
    await user.click(screen.getByRole("button", { name: "创建" }));
    await screen.findByRole("button", { name: "打开 打击候选" });
    await user.click(screen.getByRole("button", { name: "搜索工作台" }));
    await user.click(await screen.findByRole("button", { name: "选择 door.wav" }));
    await user.selectOptions(screen.getByLabelText("加入的播放列表"), "list-1");
    await user.click(screen.getByRole("button", { name: "加入列表" }));
    await waitFor(() => expect(request).toHaveBeenCalledWith("edit_playlist", expect.objectContaining({ collection_id: "list-1", add_ids: [1] })));
    await user.type(await screen.findByRole("textbox", { name: "批量标签" }), "金属, 大招");
    await user.click(screen.getByRole("button", { name: "添加标签" }));
    await waitFor(() => expect(request).toHaveBeenCalledWith("batch_annotate", { file_ids: [1], add_tags: ["金属", "大招"] }));
  });

  it("adds results to a saved layer project and starts a background render", async () => {
    const { api, request } = makeApi();
    const user = userEvent.setup();
    render(<App api={api} />);
    await user.click(await screen.findByRole("button", { name: "选择 door.wav" }));
    await user.click(screen.getByRole("button", { name: "加入分层" }));
    expect(await screen.findByRole("heading", { name: "分层工作区" })).toBeVisible();
    expect(await screen.findByLabelText("层名称")).toHaveValue("door.wav");
    await user.clear(screen.getByLabelText("偏移 (秒)"));
    await user.type(screen.getByLabelText("偏移 (秒)"), "0.5");
    await user.selectOptions(screen.getByLabelText("添加效果"), "lowpass");
    await user.click(screen.getByRole("button", { name: "添加效果" }));
    expect(screen.getByLabelText("截止频率 (Hz)")).toHaveValue(8000);
    await user.click(screen.getByRole("button", { name: "渲染并试听" }));
    await waitFor(() => expect(request).toHaveBeenCalledWith("render_project", expect.objectContaining({ project_id: "project-1", format: "wav" })));
    const saved = request.mock.calls.filter(([method]) => method === "save_project").at(-1)?.[1];
    expect(saved?.project).toEqual(expect.objectContaining({ layers: [expect.objectContaining({ fileId: 1, offset: .5, effects: [expect.objectContaining({ type: "lowpass" })] })] }));
  });

  it("routes semantic filters, preview, favorites and exports through the worker", async () => {
    const { api, request } = makeApi();
    const user = userEvent.setup();
    render(<App api={api} />);
    await screen.findByRole("button", { name: "选择 door.wav" });
    await user.click(screen.getByRole("button", { name: "CLAP 语义" }));
    await user.selectOptions(screen.getByLabelText("UCS 分类筛选"), "DOORMetl");
    await user.type(screen.getByRole("searchbox", { name: "搜索音效" }), "metal door");
    await user.click(screen.getByRole("button", { name: "应用筛选 / 结果内搜索" }));
    await waitFor(() => expect(request).toHaveBeenCalledWith("search", expect.objectContaining({ mode: "semantic", query: "metal door", filters: expect.objectContaining({ ucs: "DOORMetl" }) })));
    await user.click(screen.getByRole("button", { name: "选择 door.wav" }));
    expect(await screen.findByLabelText("音频预览")).toHaveAttribute("src", "asset:E:\\cache\\preview.wav");
    await user.click(screen.getByRole("button", { name: "收藏" }));
    expect(await screen.findByRole("button", { name: "取消收藏" })).toBeVisible();
    await user.click(screen.getByRole("button", { name: "导出 1" }));
    await waitFor(() => expect(request).toHaveBeenCalledWith("export", { file_ids: [1], destination: "E:\\Export" }));
    await user.click(screen.getByRole("button", { name: "复制文件" }));
    expect(api.transferFiles).toHaveBeenCalledWith([1], true);
    await waitFor(() => expect(request).toHaveBeenCalledWith("record_interaction", { file_ids: [1], action: "copy" }));
  });

  it("saves the executed search instead of an unsent draft and restores all filters", async () => {
    const { api, request } = makeApi();
    const user = userEvent.setup();
    render(<App api={api} />);
    await screen.findByRole("button", { name: "选择 door.wav" });
    await user.selectOptions(screen.getByLabelText("UCS 分类筛选"), "DOORMetl");
    await user.type(screen.getByLabelText("最短时长"), "2");
    await user.click(screen.getByRole("button", { name: "CLAP 语义" }));
    await user.type(screen.getByRole("searchbox", { name: "搜索音效" }), "metal door");
    await user.click(screen.getByRole("button", { name: "应用筛选 / 结果内搜索" }));
    await waitFor(() => expect(request).toHaveBeenCalledWith("search", expect.objectContaining({ mode: "semantic", query: "metal door", filters: expect.objectContaining({ minDuration: 2 }) })));
    await user.clear(screen.getByRole("searchbox", { name: "搜索音效" }));
    await user.type(screen.getByRole("searchbox", { name: "搜索音效" }), "未执行的查询");
    await user.click(screen.getByRole("button", { name: "素材管理" }));
    await user.type(screen.getByLabelText("保存搜索名称"), "两秒金属门");
    await user.click(screen.getByRole("button", { name: "保存本次搜索" }));
    await waitFor(() => expect(request).toHaveBeenCalledWith("save_search", expect.objectContaining({ options: expect.objectContaining({ query: "metal door", mode: "semantic", filters: expect.objectContaining({ ucs: "DOORMetl", minDuration: 2 }) }) })));
    await user.click(screen.getByRole("button", { name: "素材管理" }));
    await user.click(await screen.findByRole("button", { name: /^两秒金属门/ }));
    await waitFor(() => expect(screen.getByRole("searchbox", { name: "搜索音效" })).toHaveValue("metal door"));
    expect(screen.getByLabelText("UCS 分类筛选")).toHaveValue("DOORMetl");
    expect(screen.getByLabelText("最短时长")).toHaveValue(2);
    expect(request.mock.calls.filter(([method]) => method === "search").at(-1)?.[1]).toEqual(expect.objectContaining({ query: "metal door", mode: "semantic", filters: expect.objectContaining({ ucs: "DOORMetl", minDuration: 2 }) }));
  });

  it("starts a background scan without blocking the search controls", async () => {
    const { api, request } = makeApi();
    const user = userEvent.setup();
    render(<App api={api} />);
    await user.click(screen.getByRole("button", { name: "添加素材库" }));
    await waitFor(() => expect(request).toHaveBeenCalledWith("start_scan", { root: "E:\\New SFX" }));
    expect(api.scanLibrary).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "搜索" })).toBeEnabled();
  });
});

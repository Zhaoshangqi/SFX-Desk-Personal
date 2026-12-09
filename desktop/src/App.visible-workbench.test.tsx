import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import App from "./App";
import type { DesktopApi } from "./lib/backend";
import { emptyOrganization } from "./organization-model";

function harness({ warmup, scanError, slowSearch, workspaceLibraries, secondLibrary }: {
  warmup?: string; scanError?: string; slowSearch?: Promise<void>; workspaceLibraries?: string[]; secondLibrary?: boolean;
} = {}) {
  let serial = 0;
  const request = vi.fn(async (method: string, params: Record<string, unknown> = {}) => {
    if (method === "list_workspaces") return workspaceLibraries
      ? { workspaces: [{ id: "fixture", name: "Fixture", libraryIds: workspaceLibraries }], activeId: "fixture" }
      : { workspaces: [], activeId: null };
    if (method === "search_result_facets") return null;
    if (method === "organization") return emptyOrganization;
    if (method === "list_search_nodes") return null;
    if (method === "jobs") return [];
    if (method === "health") return { files: 3, vectors: 3, freeBytes: 0, searchWarmup: { state: warmup } };
    if (method === "start_scan" && scanError) throw new Error(scanError);
    if (method === "facets") return { categories: [{ catid: "AIR", category: "Air", subcategory: "Air", categoryZh: "气体", subcategoryZh: "空气", count: 3 }], history: [] };
    if (method === "search") {
      if (params.query === "slow") await slowSearch;
      if (params.mode === "audio" && String(params.sort).startsWith("similarity-")) {
        const hits = [{ ...file, id: 2, fileName: "near.wav", semanticScore: .92 }, { ...file, id: 3, fileName: "far.wav", semanticScore: .31 }];
        const filters = params.filters as { libraryId?: string; pathPrefix?: string; libraryIds?: string[] };
        if (secondLibrary && !filters.libraryId && !filters.pathPrefix && (!filters.libraryIds || filters.libraryIds.includes("boom"))) {
          hits.unshift({ ...file, id: 4, libraryId: "boom", path: "E:\\boom\\cross.wav", fileName: "cross.wav", semanticScore: .97 });
        }
        if (params.sort === "similarity-asc") hits.reverse();
        return { sessionId: `session-${++serial}`, results: hits, total: 2, totalIsExact: true, elapsedMs: 1, hasMore: false };
      }
      const result = params.query === "slow" ? { ...file, id: 2, fileName: "late.wav" } : file;
      return { sessionId: `session-${++serial}`, results: [result], total: 3, totalIsExact: true, elapsedMs: 1, hasMore: false, withinResults: Boolean(params.within_session) };
    }
    if (method === "detail") return file;
    if (method === "preview") return { path: "E:\\fixture\\preview.wav", duration: 1, peaks: [.5], fileId: 1, sourceIdentity: "preview-fixture" };
    if (method === "package_covers") return { byFile: { "1": "pack" }, covers: { pack: {
      packageId: "pack", libraryId: "air", pathPrefix: "E:\\fixture\\Pack", packageName: "Air Foley Pack",
      src: params.thumbnail ? "data:image/webp;base64,dGh1bWI=" : "data:image/webp;base64,c2FtcGxl",
    } } };
    return null;
  });
  const api = { request, toAssetUrl: (path: string) => path, listLibraries: async () => [
    { id: "air", name: "Air", rootPath: "E:\\fixture", fileCount: 3, status: "ready" },
    ...(secondLibrary ? [{ id: "boom", name: "Boom", rootPath: "E:\\boom", fileCount: 1, status: "ready" }] : []),
  ], inspectSoundSeekerIndex: async () => ({ detected: false, libraries: [] }) } as unknown as DesktopApi;
  return { api, request, searches: () => request.mock.calls.filter(([method]) => method === "search").map(([, params]) => params) };
}

const file = { id: 1, libraryId: "air", path: "E:\\fixture\\Pack\\Wind\\air.wav", parentPath: "E:\\fixture\\Pack\\Wind", fileName: "air.wav", extension: "wav", sizeBytes: 100, ucsCatid: "AIR", description: "A gentle wind" };

beforeEach(() => localStorage.clear());

it("keeps independent search tabs and switches without fetching or discarding state", async () => {
  localStorage.setItem("sfx-desk-multicolumn-enabled", "false");
  const backend = harness();
  render(<App api={backend.api} />);
  fireEvent.click(await screen.findByRole("button", { name: "选择 air.wav" }));
  const search = screen.getByRole("searchbox", { name: "搜索音效" });
  fireEvent.change(search, { target: { value: "first draft" } });
  const main = screen.getByRole("tab", { name: "切换到结果栏 搜索结果" });
  const add = screen.getByRole("button", { name: "新建搜索" });
  expect(add.closest("main")).toBeTruthy();
  const initialCalls = backend.searches().length;
  fireEvent.click(add);
  expect(search).toHaveFocus();
  expect(search).toHaveValue("");
  expect(backend.searches()).toHaveLength(initialCalls);
  fireEvent.change(search, { target: { value: "metal" } });
  fireEvent.submit(screen.getByRole("form", { name: "搜索控制" }));
  await waitFor(() => expect(backend.searches()).toHaveLength(initialCalls + 1));
  fireEvent.click(main);
  expect(search).toHaveValue("first draft");
  expect(screen.getByRole("complementary", { name: "音效详情" })).toHaveTextContent("air.wav");
  const secondTab = screen.getByRole("tab", { name: "切换到结果栏 新搜索" });
  fireEvent.click(secondTab);
  expect(search).toHaveValue("metal");
  fireEvent.keyDown(secondTab, { key: "F2" });
  const rename = screen.getByRole("textbox", { name: "标签名称 新搜索" });
  fireEvent.change(rename, { target: { value: "Metal" } });
  fireEvent.keyDown(rename, { key: "Enter" });
  fireEvent.click(screen.getByRole("button", { name: "关闭标签 Metal" }));
  expect(search).toHaveValue("first draft");
  expect(backend.searches()).toHaveLength(initialCalls + 1);
});

it("discards a closed tab's late response without touching its neighbor", async () => {
  let resolve!: () => void;
  const backend = harness({ slowSearch: new Promise((done) => { resolve = done; }) });
  render(<App api={backend.api} />);
  await screen.findByRole("button", { name: "选择 air.wav" });
  fireEvent.click(screen.getByRole("button", { name: "新建搜索" }));
  fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: "slow" } });
  fireEvent.submit(screen.getByRole("form", { name: "搜索控制" }));
  await waitFor(() => expect(backend.searches().at(-1)?.query).toBe("slow"));
  fireEvent.click(screen.getByRole("button", { name: "关闭标签 新搜索" }));
  await act(async () => resolve());
  expect(screen.queryByRole("button", { name: "选择 late.wav" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "选择 air.wav" })).toBeVisible();
});

it("opens the indexed parent folder in a separate tab without inheriting the query", async () => {
  const backend = harness();
  render(<App api={backend.api} />);
  fireEvent.click(await screen.findByRole("button", { name: "选择 air.wav" }));
  const search = screen.getByRole("searchbox", { name: "搜索音效" });
  fireEvent.change(search, { target: { value: "keep this" } });
  const path = screen.getByRole("navigation", { name: "来源目录" });
  fireEvent.click(within(path).getByRole("button", { name: "Pack" }));
  await waitFor(() => expect(backend.searches()).toHaveLength(2));
  expect(backend.searches()[1]).toMatchObject({ query: "", filters: { libraryId: "air", pathPrefix: "E:\\fixture\\Pack" } });
  expect(screen.getByRole("tab", { name: "切换到结果栏 Pack" })).toHaveAttribute("aria-selected", "true");
  fireEvent.click(screen.getByRole("tab", { name: "切换到结果栏 搜索结果" }));
  expect(search).toHaveValue("keep this");
  const restored = screen.getByRole("navigation", { name: "来源目录" });
  fireEvent.click(within(restored).getByRole("button", { name: "Pack" }));
  expect(backend.searches()).toHaveLength(2);
});

it("switches and remembers the interface theme without resetting the current search", async () => {
  const backend = harness();
  const view = render(<App api={backend.api} />);
  const row = await screen.findByRole("button", { name: "选择 air.wav" });
  const searches = backend.searches().length;
  expect(document.documentElement).toHaveAttribute("data-theme", "dark");
  const settings = screen.getByRole("button", { name: "切换主题" });
  settings.focus();
  fireEvent.click(settings);
  expect(document.documentElement).toHaveAttribute("data-theme", "light");
  expect(row).toBeVisible();
  expect(backend.searches()).toHaveLength(searches);
  expect(settings).toHaveFocus();
  view.unmount();

  render(<App api={harness().api} />);
  await screen.findByRole("button", { name: "选择 air.wav" });
  expect(document.documentElement).toHaveAttribute("data-theme", "light");
  fireEvent.click(screen.getByRole("button", { name: "切换主题" }));
  expect(document.documentElement).toHaveAttribute("data-theme", "dark");
});

it("keeps idle index chatter out of the workbench without hiding library statistics", async () => {
  render(<App api={harness().api} />);
  await screen.findByRole("button", { name: "选择 air.wav" });
  expect(screen.getByText("1 个库 · 3 个素材")).toBeVisible();
  expect(screen.queryByText("未开始扫描")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "库与索引" })).toBeVisible();
  expect(screen.queryByText("每栏保留独立结果；新栏打开不重复检索。")).not.toBeInTheDocument();
});

it("still shows an index action failure that happened before a background job existed", async () => {
  render(<App api={harness({ scanError: "共享目录不可访问" }).api} />);
  await screen.findByRole("button", { name: "选择 air.wav" });
  fireEvent.click(screen.getByRole("button", { name: "库与索引" }));
  fireEvent.click(await screen.findByRole("button", { name: "补齐信息 / 增量扫描 Air" }));
  await screen.findByText("共享目录不可访问");
  fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
  const footer = screen.getByRole("contentinfo", { name: "索引状态栏" });
  expect(within(footer).getByRole("alert")).toHaveTextContent("共享目录不可访问");
});

it("does not tell users to wait after semantic warmup finished with errors", async () => {
  render(<App api={harness({ warmup: "partial" }).api} />);
  await screen.findByRole("button", { name: "选择 air.wav" });
  expect(screen.queryByText("语义搜索准备中")).not.toBeInTheDocument();
  expect(screen.getByLabelText("搜索引擎准备状态")).toHaveTextContent("关键词和素材浏览可用");
});

it("shows the selected sound pack's original cover above the file details", async () => {
  localStorage.setItem("sfx-desk-library-cover:air", "data:image/webp;base64,b2xk");
  render(<App api={harness().api} />);
  fireEvent.click(await screen.findByRole("button", { name: "选择 air.wav" }));
  const details = screen.getByRole("complementary", { name: "音效详情" });
  const cover = await within(details).findByRole("img", { name: "Air Foley Pack 封面" });
  expect(cover).toHaveAttribute("src", "data:image/webp;base64,c2FtcGxl");
  expect(cover.compareDocumentPosition(within(details).getByText("文件信息")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(within(details).queryByRole("button", { name: /设置音效库封面|更换音效库封面/ })).not.toBeInTheDocument();
});

it("uses a lazy row thumbnail, groups the gallery by pack, and navigates to the exact package", async () => {
  class VisibleCover {
    constructor(private readonly callback: IntersectionObserverCallback) {}
    observe(target: Element) {
      if (target.classList.contains("package-thumbnail")) this.callback([{ target, isIntersecting: true } as IntersectionObserverEntry], this as unknown as IntersectionObserver);
    }
    disconnect() {}
  }
  const backend = harness();
  vi.stubGlobal("IntersectionObserver", VisibleCover);
  try {
    render(<App api={backend.api} />);
    const row = await screen.findByRole("button", { name: "选择 air.wav" });
    await waitFor(() => expect(row.querySelector(".package-thumbnail img")).toHaveAttribute("src", "data:image/webp;base64,dGh1bWI="));
    expect(backend.request.mock.calls.filter(([method]) => method === "package_covers").map(([, params]) => params)).toEqual([{ file_ids: [1], thumbnail: true }]);
    fireEvent.click(row);
    const detail = screen.getByRole("complementary", { name: "音效详情" });
    const original = await within(detail).findByRole("figure", { name: "音效包封面" });
    const image = within(original).getByRole("img", { name: "Air Foley Pack 封面" });
    expect(image).toHaveAttribute("src", "data:image/webp;base64,c2FtcGxl");
    expect(detail.querySelectorAll(".package-gallery button")).toHaveLength(1);
    const search = screen.getByRole("searchbox", { name: "搜索音效" });
    fireEvent.change(search, { target: { value: "previous search" } });
    fireEvent.click(image.closest("button")!);
    await waitFor(() => expect(backend.searches()).toHaveLength(2));
    expect(backend.searches()[1]).toMatchObject({ query: "", filters: { libraryId: "air", pathPrefix: "E:\\fixture\\Pack" } });
    expect(screen.getByRole("tab", { name: "切换到结果栏 Air Foley Pack" })).toHaveAttribute("aria-selected", "true");
    fireEvent.click(screen.getByRole("tab", { name: "切换到结果栏 搜索结果" }));
    expect(search).toHaveValue("previous search");
  } finally { vi.unstubAllGlobals(); }
});

it("clears an executed library scope without accidentally submitting unrelated filter drafts", async () => {
  const backend = harness();
  render(<App api={backend.api} />);
  await screen.findByRole("button", { name: "选择 air.wav" });
  fireEvent.click(screen.getByRole("tab", { name: "路径" }));
  fireEvent.click(screen.getByRole("button", { name: "选择目录 Air" }));
  await waitFor(() => expect(backend.searches()).toHaveLength(2));
  fireEvent.click(screen.getByRole("button", { name: "更多筛选" }));
  fireEvent.change(screen.getByLabelText("格式筛选"), { target: { value: "mp3" } });
  expect(within(screen.getByRole("region", { name: "当前生效条件" })).queryByRole("button", { name: "清除格式筛选" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "清除音效库筛选" }));
  await waitFor(() => expect(backend.searches()).toHaveLength(3));
  expect(backend.searches()[2]).toMatchObject({ filters: {} });
  expect(backend.searches()[2]).not.toHaveProperty("within_session");
});

it("finds sounds across libraries from a package, pins the reference, and sorts in the backend", async () => {
  const backend = harness({ secondLibrary: true });
  render(<App api={backend.api} />);
  fireEvent.click(await screen.findByRole("button", { name: "选择 air.wav" }));
  fireEvent.click(await screen.findByRole("button", { name: "浏览音效包 Air Foley Pack" }));
  fireEvent.click(await screen.findByRole("button", { name: "选择 air.wav" }));
  fireEvent.click(screen.getByRole("button", { name: "查找相似" }));
  await screen.findByRole("button", { name: "选择 near.wav" });
  const scope = screen.getByRole("region", { name: "当前生效条件" });
  expect(scope).toHaveTextContent("全部素材库");
  expect(scope).not.toHaveTextContent("Pack");
  expect(within(scope).queryByRole("button", { name: "清除路径筛选" })).toBeNull();
  expect(backend.searches().at(-1)).toMatchObject({ query: "", mode: "audio", reference_id: 1, sort: "similarity-desc" });
  expect(backend.searches().at(-1)).toHaveProperty("filters", {});
  const reference = screen.getByRole("button", { name: "试听参考 air.wav" });
  expect(reference).not.toHaveTextContent("1.00");
  const matches = () => screen.getAllByRole("button", { name: /^选择 (cross|near|far)/ }).map((element) => element.getAttribute("aria-label"));
  expect(matches()).toEqual(["选择 cross.wav", "选择 near.wav", "选择 far.wav"]);
  fireEvent.click(screen.getByRole("button", { name: "相似度升序" }));
  await waitFor(() => expect(matches()).toEqual(["选择 far.wav", "选择 near.wav", "选择 cross.wav"]));
  expect(backend.searches().at(-1)).toMatchObject({ reference_id: 1, sort: "similarity-asc" });
  expect(backend.searches().at(-1)).toHaveProperty("filters", {});
  expect(screen.getAllByRole("button", { name: "试听参考 air.wav" })).toHaveLength(1);
});

it("opens all materials without replacing the scoped similarity tab", async () => {
  const backend = harness();
  render(<App api={backend.api} />);
  fireEvent.click(await screen.findByRole("button", { name: "选择 air.wav" }));
  fireEvent.click(screen.getByRole("button", { name: "查找相似" }));
  await screen.findByRole("button", { name: "选择 near.wav" });
  const similarityCount = backend.searches().length;
  fireEvent.click(screen.getByRole("button", { name: "全部" }));
  await screen.findByRole("tab", { name: "切换到结果栏 全部素材" });
  await screen.findByRole("button", { name: "选择 air.wav" });
  fireEvent.click(screen.getByRole("tab", { name: "切换到结果栏 搜索结果" }));
  fireEvent.click(screen.getByRole("button", { name: "查找相似" }));
  expect(screen.getByRole("button", { name: "选择 near.wav" })).toBeVisible();
  expect(screen.getByRole("button", { name: "试听参考 air.wav" })).toBeVisible();
  expect(backend.searches()).toHaveLength(similarityCount + 1);
});

it("does not inherit the source folder or change its tab when finding similar", async () => {
  const backend = harness();
  render(<App api={backend.api} />);
  fireEvent.click(await screen.findByRole("button", { name: "选择 air.wav" }));
  fireEvent.click(within(screen.getByRole("navigation", { name: "来源目录" })).getByRole("button", { name: "Wind" }));
  await waitFor(() => expect(backend.searches().at(-1)).toMatchObject({
    filters: { libraryId: "air", pathPrefix: "E:\\fixture\\Pack\\Wind" },
  }));
  fireEvent.click(await screen.findByRole("button", { name: "选择 air.wav" }));
  fireEvent.click(screen.getByRole("button", { name: "查找相似" }));
  await screen.findByRole("button", { name: "选择 near.wav" });
  expect(backend.searches().at(-1)).toMatchObject({
    sort: "similarity-desc", reference_id: 1,
  });
  expect(backend.searches().at(-1)).toHaveProperty("filters", {});
  fireEvent.click(screen.getByRole("tab", { name: "切换到结果栏 Wind" }));
  expect(screen.getByRole("region", { name: "当前生效条件" })).toHaveTextContent("Pack\\Wind");
});

it("searches every library in the selected workspace without inheriting the source library", async () => {
  const backend = harness({ secondLibrary: true, workspaceLibraries: ["air", "boom"] });
  render(<App api={backend.api} />);
  fireEvent.click(await screen.findByRole("button", { name: "选择 air.wav" }));
  fireEvent.click(screen.getByRole("button", { name: "查找相似" }));
  expect(await screen.findByRole("button", { name: "选择 cross.wav" })).toBeVisible();
  expect(backend.searches().at(-1)).toHaveProperty("filters", { libraryIds: ["air", "boom"] });
  expect(screen.getByRole("region", { name: "当前生效条件" })).toHaveTextContent("工作区范围：Air、Boom");
});

it("stops the old tab's source when another pane is focused in tab split mode", async () => {
  const pause = vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
  try {
    render(<App api={harness().api} />);
    await screen.findByRole("button", { name: "选择 air.wav" });
    fireEvent.click(screen.getByRole("button", { name: "新建搜索" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "多栏结果" }));
    fireEvent.click(screen.getByRole("tab", { name: "切换到结果栏 搜索结果" }));
    fireEvent.click(screen.getByRole("button", { name: "选择 air.wav" }));
    const audio = await screen.findByLabelText("音频预览");
    await waitFor(() => expect(audio).toHaveAttribute("src", "E:\\fixture\\preview.wav"));
    pause.mockClear();
    fireEvent.click(screen.getByRole("button", { name: "聚焦结果栏 新搜索" }));
    expect(pause.mock.instances).toContain(audio);
    expect(screen.queryByLabelText("音频预览")).not.toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "切换到结果栏 新搜索" })).toHaveAttribute("aria-selected", "true");
  } finally { pause.mockRestore(); }
});

it("keeps common controls and scope visible while secondary options are collapsed", async () => {
  render(<App api={harness().api} />);
  await screen.findByRole("button", { name: "选择 air.wav" });
  expect(screen.getByLabelText("结果排序")).toBeVisible();
  const more = screen.getByRole("button", { name: "更多筛选" });
  expect(more).toHaveAttribute("aria-expanded", "false");
  expect(screen.queryByRole("combobox", { name: "格式筛选" })).not.toBeInTheDocument();
  expect(screen.getByRole("searchbox", { name: "结果内搜索" })).toBeVisible();
  expect(screen.getByRole("region", { name: "当前生效条件" })).toBeVisible();
  fireEvent.click(more);
  expect(more).toHaveAttribute("aria-expanded", "true");
  fireEvent.change(screen.getByRole("combobox", { name: "格式筛选" }), { target: { value: "mp3" } });
  fireEvent.click(more);
  expect(screen.queryByRole("combobox", { name: "格式筛选" })).not.toBeInTheDocument();
  fireEvent.click(more);
  expect(screen.getByRole("combobox", { name: "格式筛选" })).toHaveValue("mp3");
  fireEvent.click(screen.getByRole("button", { name: "选择 air.wav" }));
  const details = screen.getByRole("complementary", { name: "音效详情" });
  const location = within(details).getByText(file.path).closest("details");
  expect(location).not.toHaveAttribute("open");
});

it("opens batch and index workspaces without overlaying the results", async () => {
  render(<App api={harness().api} />);
  await screen.findByRole("button", { name: "选择 air.wav" });
  fireEvent.click(screen.getByRole("button", { name: "批量搜索" }));
  expect(screen.getByRole("region", { name: "批量搜索工作区" })).toBeVisible();
  expect(screen.queryByRole("region", { name: "搜索结果" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "库与索引" }));
  expect(screen.getByRole("region", { name: "库与索引工作区" })).toBeVisible();
  expect(screen.getByRole("region", { name: "补齐素材库信息" })).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
  expect(screen.getByRole("button", { name: "选择 air.wav" })).toBeVisible();
});

it("separates explicit result refinement from global search and displays applied scope", async () => {
  const backend = harness();
  render(<App api={backend.api} />);
  await screen.findByRole("button", { name: "选择 air.wav" });
  fireEvent.click(screen.getByRole("tab", { name: "路径" }));
  fireEvent.click(screen.getByRole("button", { name: "选择目录 Air" }));
  await waitFor(() => expect(backend.searches()).toHaveLength(2));
  expect(within(screen.getByRole("region", { name: "当前生效条件" })).getByRole("button", { name: /清除.*路径/ })).toBeVisible();
  fireEvent.change(screen.getByRole("searchbox", { name: "结果内搜索" }), { target: { value: "wind" } });
  fireEvent.click(screen.getByRole("button", { name: "搜索当前结果" }));
  await waitFor(() => expect(backend.searches()).toHaveLength(3));
  expect(backend.searches()[2]).toMatchObject({ query: "wind", filters: { libraryId: "air", pathPrefix: "E:\\fixture" }, within_session: "session-2" });
  fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: "metal" } });
  fireEvent.submit(screen.getByRole("form", { name: "搜索控制" }));
  await waitFor(() => expect(backend.searches()).toHaveLength(4));
  expect(backend.searches()[3]).toMatchObject({ query: "metal", filters: {} });
  expect(backend.searches()[3]).not.toHaveProperty("within_session");
});

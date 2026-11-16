import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import App from "./App";
import type { DesktopApi } from "./lib/backend";
import { emptyOrganization } from "./organization-model";

function backend(activeId: string | null = null) {
  let state = { activeId, workspaces: [{ id: "fps", name: "FPS", libraryIds: ["air"] }, { id: "empty", name: "空工作区", libraryIds: [] }] };
  let serial = 0;
  const request = vi.fn(async (method: string, params: Record<string, unknown> = {}): Promise<unknown> => {
    if (method === "list_workspaces") return state;
    if (method === "start_scan") return { jobId: "new-job", libraryId: "new-library" };
    if (method === "save_workspace") return state = { ...state, workspaces: state.workspaces.map((group) => group.id === params.id ? { ...group, name: params.name as string, libraryIds: params.library_ids as string[] } : group) };
    if (method === "select_workspace") return state = { ...state, activeId: params.workspace_id as string | null };
    if (method === "organization") return emptyOrganization;
    if (method === "list_search_nodes") return null;
    if (method === "jobs") return [];
    if (method === "health") return { files: 3, vectors: 3, freeBytes: 0 };
    if (method === "facets") return { categories: [{ catid: "AIR", category: "AIR", categoryZh: "气体", subcategory: "Air", count: 3 }], history: [] };
    if (method === "search_result_facets") return { total: 3, categories: [{ category: "AIR", categoryZh: "气体", count: 3 }], uncategorized: 0 };
    if (method === "search") return { sessionId: `session-${++serial}`, results: [{ id: 1, libraryId: "air", path: "E:\\fixture\\air.wav", parentPath: "E:\\fixture", fileName: "air.wav", extension: "wav", sizeBytes: 100 }], total: 3, totalIsExact: true, elapsedMs: 1, hasMore: false, withinResults: Boolean(params.within_session), warning: null };
    return null;
  });
  const inspectSoundSeekerIndex = vi.fn(async () => ({ detected: false, libraries: [] }));
  const api = { request, inspectSoundSeekerIndex, chooseLibrary: async () => "E:\\new-library", listLibraries: async () => [{ id: "air", name: "Air", rootPath: "E:\\air", fileCount: 3, status: "ready" }, { id: "boom", name: "Boom", rootPath: "E:\\boom", fileCount: 9, status: "ready" }] } as unknown as DesktopApi;
  return { api, request, inspectSoundSeekerIndex, searches: () => request.mock.calls.filter(([method]) => method === "search").map(([, params]) => params) };
}

beforeEach(() => localStorage.clear());

it("only submits the latest query after delayed workspace startup", async () => {
  const test = backend();
  const implementation = test.request.getMockImplementation()!;
  let finish: (value: unknown) => void = () => {};
  test.request.mockImplementation((method, params) => method === "list_workspaces" ? new Promise((resolve) => { finish = resolve; }) : implementation(method, params));
  render(<App api={test.api} />);
  await waitFor(() => expect(test.request).toHaveBeenCalledWith("list_workspaces"));
  for (const query of ["old", "new"]) {
    fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: query } });
    fireEvent.submit(screen.getByRole("form", { name: "搜索控制" }));
  }
  await act(async () => { finish({ activeId: null, workspaces: [] }); });
  await waitFor(() => expect(test.searches().some((params) => params?.query === "new")).toBe(true));
  expect(test.searches().map((params) => params?.query)).toEqual(["new"]);
  expect(screen.getByRole("searchbox", { name: "搜索音效" })).toHaveValue("new");
});

it("adds a newly scanned library to the workspace that initiated the import without rescanning", async () => {
  const test = backend("fps");
  render(<App api={test.api} />);
  await screen.findByRole("button", { name: "选择 air.wav" });
  fireEvent.click(screen.getByRole("button", { name: "添加素材库" }));
  await waitFor(() => expect(test.request).toHaveBeenCalledWith("save_workspace", { id: "fps", name: "FPS", library_ids: ["air", "new-library"] }));
  expect(test.request.mock.calls.filter(([method]) => method === "start_scan")).toHaveLength(1);
  expect(await screen.findByText(/已加入工作区.*FPS/)).toBeVisible();
});

it("loads only the persisted workspace, and global submissions keep that library group", async () => {
  const test = backend("fps");
  render(<App api={test.api} />);
  await screen.findByRole("button", { name: "选择 air.wav" });
  expect(test.searches()[0]).toMatchObject({ filters: { libraryIds: ["air"] } });
  expect(screen.getByRole("combobox", { name: "搜索工作区" })).toHaveValue("fps");
  fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: "fire" } });
  fireEvent.submit(screen.getByRole("form", { name: "搜索控制" }));
  await waitFor(() => expect(test.searches()).toHaveLength(2));
  expect(test.searches()[1]).toMatchObject({ query: "fire", filters: { libraryIds: ["air"] } });
  expect(test.searches()[1]).not.toHaveProperty("within_session");
});

it("switching to an empty workspace never silently searches every library", async () => {
  const test = backend();
  render(<App api={test.api} />);
  await screen.findByRole("button", { name: "选择 air.wav" });
  fireEvent.change(screen.getByRole("combobox", { name: "搜索工作区" }), { target: { value: "empty" } });
  await waitFor(() => expect(test.searches()).toHaveLength(2));
  expect(test.searches()[1]).toMatchObject({ query: "", filters: { libraryIds: [] } });
  expect(within(screen.getByRole("region", { name: "当前生效条件" })).getByText(/空工作区|0 个库/)).toBeVisible();
});

it("does not inspect the original index on startup or normal library management", async () => {
  const test = backend();
  render(<App api={test.api} />);
  await screen.findByRole("button", { name: "选择 air.wav" });
  expect(test.inspectSoundSeekerIndex).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "库与索引" }));
  expect(screen.getByRole("region", { name: "工作区管理" })).toBeVisible();
  expect(screen.queryByRole("region", { name: "SoundSeeker 索引迁移状态" })).toBeNull();
  expect(test.inspectSoundSeekerIndex).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "导入 SoundSeeker 索引" }));
  await waitFor(() => expect(test.inspectSoundSeekerIndex).toHaveBeenCalledTimes(1));
});

it("category chips refine the complete executed snapshot and ignore unsent drafts", async () => {
  const test = backend("fps");
  render(<App api={test.api} />);
  await screen.findByRole("button", { name: "选择 air.wav" });
  fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: "unsent" } });
  fireEvent.change(screen.getByLabelText("格式筛选"), { target: { value: "mp3" } });
  fireEvent.click(await screen.findByRole("button", { name: "筛选气体 3条" }));
  await waitFor(() => expect(test.searches()).toHaveLength(2));
  expect(test.searches()[1]).toMatchObject({ query: "", mode: "keyword", filters: { libraryIds: ["air"], ucsCategory: "AIR" }, within_session: "session-1" });
  expect((test.searches()[1]?.filters as Record<string, unknown>).extension).toBeUndefined();
});

it("keeps new similarity searches inside the selected workspace", async () => {
  const test = backend("fps");
  render(<App api={test.api} />);
  fireEvent.click(await screen.findByRole("button", { name: "选择 air.wav" }));
  fireEvent.click(within(screen.getByRole("complementary", { name: "音效详情" })).getByRole("button", { name: "相似音效" }));
  await waitFor(() => expect(test.searches()).toHaveLength(2));
  expect(test.searches()[1]).toMatchObject({ mode: "audio", reference_id: 1, filters: { libraryIds: ["air"] } });
});

it("a new similarity column does not inherit the restored history's older workspace", async () => {
  const test = backend("fps");
  render(<App api={test.api} />);
  await screen.findByRole("button", { name: "选择 air.wav" });
  fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: "old" } });
  fireEvent.submit(screen.getByRole("form", { name: "搜索控制" }));
  await screen.findByRole("button", { name: "切换搜索 old" });
  fireEvent.change(screen.getByRole("combobox", { name: "搜索工作区" }), { target: { value: "empty" } });
  await waitFor(() => expect(test.searches()).toHaveLength(3));
  fireEvent.click(screen.getByRole("button", { name: "切换搜索 old" }));
  await waitFor(() => expect(test.searches()).toHaveLength(4));
  fireEvent.click(screen.getByRole("button", { name: "选择 air.wav" }));
  fireEvent.click(within(screen.getByRole("complementary", { name: "音效详情" })).getByRole("button", { name: "相似音效" }));
  await waitFor(() => expect(test.searches()).toHaveLength(5));
  expect(test.searches()[4]).toMatchObject({ mode: "audio", filters: { libraryIds: [] } });
  fireEvent.change(screen.getByRole("searchbox", { name: "结果内搜索" }), { target: { value: "light" } });
  fireEvent.click(screen.getByRole("button", { name: "搜索当前结果" }));
  await waitFor(() => expect(test.searches()).toHaveLength(6));
  expect(test.searches()[5]).toMatchObject({ query: "light", filters: { libraryIds: [] }, within_session: "session-5" });
});

it("freezes the batch parent before waiting for workspace changes", async () => {
  const test = backend("fps");
  const implementation = test.request.getMockImplementation()!;
  let finish: () => void = () => {};
  test.request.mockImplementation((method, params) => method === "select_workspace" ? new Promise<void>((resolve) => { finish = resolve; }).then(() => implementation(method, params)) : implementation(method, params));
  render(<App api={test.api} />);
  await screen.findByRole("button", { name: "选择 air.wav" });
  for (const query of ["parent-A", "parent-B"]) {
    fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: query } });
    fireEvent.submit(screen.getByRole("form", { name: "搜索控制" }));
    await screen.findByRole("button", { name: `切换搜索 ${query}` });
  }
  fireEvent.click(screen.getByRole("button", { name: "切换搜索 parent-A" }));
  await waitFor(() => expect(test.searches()).toHaveLength(4));
  fireEvent.change(screen.getByRole("combobox", { name: "搜索工作区" }), { target: { value: "empty" } });
  await waitFor(() => expect(test.request).toHaveBeenCalledWith("select_workspace", { workspace_id: "empty" }));
  fireEvent.click(screen.getByRole("checkbox", { name: "在当前全部结果内搜索" }));
  fireEvent.click(within(screen.getByRole("navigation", { name: "功能导航" })).getByRole("button", { name: "批量搜索" }));
  fireEvent.change(screen.getByRole("textbox", { name: "批量查询内容" }), { target: { value: "bulk" } });
  fireEvent.click(screen.getByRole("button", { name: "执行批量" }));
  fireEvent.click(within(screen.getByRole("navigation", { name: "功能导航" })).getByRole("button", { name: "搜索工作台" }));
  fireEvent.click(screen.getByRole("button", { name: "切换搜索 parent-B" }));
  await waitFor(() => expect(test.searches()).toHaveLength(5));
  await act(async () => { finish(); });
  await waitFor(() => expect(test.searches().some((params) => params?.query === "bulk")).toBe(true));
  expect(test.searches().find((params) => params?.query === "bulk")).toMatchObject({ within_session: "session-4", filters: { libraryIds: ["air"] } });
  expect(screen.getByRole("searchbox", { name: "搜索音效" })).toHaveValue("parent-B");
});

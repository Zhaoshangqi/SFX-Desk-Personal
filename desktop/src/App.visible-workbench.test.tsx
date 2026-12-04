import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import App from "./App";
import type { DesktopApi } from "./lib/backend";
import { emptyOrganization } from "./organization-model";

function harness() {
  let serial = 0;
  const request = vi.fn(async (method: string, params: Record<string, unknown> = {}) => {
    if (method === "list_workspaces") return { workspaces: [], activeId: null };
    if (method === "search_result_facets") return null;
    if (method === "organization") return emptyOrganization;
    if (method === "list_search_nodes") return null;
    if (method === "jobs") return [];
    if (method === "health") return { files: 3, vectors: 3, freeBytes: 0 };
    if (method === "facets") return { categories: [{ catid: "AIR", category: "Air", subcategory: "Air", categoryZh: "气体", subcategoryZh: "空气", count: 3 }], history: [] };
    if (method === "search") return { sessionId: `session-${++serial}`, results: [{ id: 1, libraryId: "air", path: "E:\\fixture\\air.wav", parentPath: "E:\\fixture", fileName: "air.wav", extension: "wav", sizeBytes: 100, ucsCatid: "AIR", description: "A gentle wind" }], total: 3, totalIsExact: true, elapsedMs: 1, hasMore: false, withinResults: Boolean(params.within_session) };
    if (method === "detail") return {};
    if (method === "package_cover") return { packageName: "Air Foley Pack", src: "data:image/webp;base64,c2FtcGxl" };
    return null;
  });
  const api = { request, listLibraries: async () => [{ id: "air", name: "Air", rootPath: "E:\\fixture", fileCount: 3, status: "ready" }], inspectSoundSeekerIndex: async () => ({ detected: false, libraries: [] }) } as unknown as DesktopApi;
  return { api, searches: () => request.mock.calls.filter(([method]) => method === "search").map(([, params]) => params) };
}

beforeEach(() => localStorage.clear());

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
  const location = within(details).getByText("E:\\fixture\\air.wav").closest("details");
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

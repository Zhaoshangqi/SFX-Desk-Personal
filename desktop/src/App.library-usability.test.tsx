import { revealHistoryActions } from "./test/history-actions";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import type { DesktopApi } from "./lib/backend";
import type { SavedSearchNode, SoundSeekerLibraryStatus } from "./contracts";
import { emptyOrganization } from "./organization-model";
import workbenchCss from "./styles/workbench.css?raw";
import historyCss from "./styles/search-history.css?raw";

const source: SoundSeekerLibraryStatus = { libraryId: "source-native-id", displayName: "Source library", sourcePath: "E:\\fixtures\\audio", discoveredCount: 42, browsableCount: 42, searchableCount: 40, failures: 0, embeddingSpaceId: "clap-lora-v3", encoderVersion: "fixture", vectorsComplete: true, vectorArtifactsValid: true, importState: "ready", statusMessage: "Ready" };
const imported = { sourceLibraryId: source.libraryId, libraryId: "owned-generation-id", files: 42, vectors: 40 };
const node = (index: number): SavedSearchNode => ({ id: `saved-${index}`, parentId: null, options: { query: `query-${index}`, mode: "keyword", sort: "name", filters: {} }, title: `Search ${index}`, collapsed: false, offset: 0, total: 42, selectedId: null, scrollTop: 0, createdAt: "2026-09-09", updatedAt: "2026-09-09" });
function deferred() {
  let resolve!: (value: unknown) => void;
  const promise = new Promise<unknown>((accept) => { resolve = accept; });
  return { promise, resolve };
}
function harness({ importedLibraries, sources = [source], nodes = [] }: { importedLibraries?: typeof imported[]; sources?: SoundSeekerLibraryStatus[]; nodes?: SavedSearchNode[] } = {}) {
  const data = { health: { files: 42, vectors: 40, dataRoot: "E:\\owned-profile", modelRoot: "E:\\models", freeBytes: 100, ...(importedLibraries === undefined ? {} : { importedLibraries }) }, nodes };
  const response = { results: [], sessionId: "fixture-session", total: 42, hasMore: false, elapsedMs: 0, warning: null, totalIsExact: true };
  const request = vi.fn(async (method: string, params: Record<string, unknown> = {}): Promise<unknown> => {
    if (method === "list_workspaces") return { workspaces: [], activeId: null };
    if (method === "search_result_facets") return null;
    if (method === "health") return data.health;
    if (method === "jobs") return [];
    if (method === "facets") return { history: [], categories: [{ catid: "DOORWood", category: "DOORS", subcategory: "Wood", categoryZh: "门", subcategoryZh: "木门", count: 42 }] };
    if (method === "organization") return emptyOrganization;
    if (method === "list_search_nodes") return { version: 1, nodes: data.nodes, activeId: null, limits: { maxNodes: 32, maxRows: 2000000, maxBytes: 134217728 } };
    if (method === "search") return response;
    if (method === "save_search_node") return { ...node(99), id: params.node_id };
    if (method === "import_index") return { files: 42, vectors: 40, reused: true };
    if (method === "delete_search_node") { data.nodes = data.nodes.filter((entry) => entry.id !== params.node_id); return { deletedIds: [params.node_id], activeId: null }; }
    if (method === "update_search_node") return { ...data.nodes.find((entry) => entry.id === params.node_id), ...params };
    return null;
  });
  const api = { request, listLibraries: vi.fn().mockResolvedValue([]), inspectSoundSeekerIndex: vi.fn().mockResolvedValue({ detected: sources.length > 0, indexRoot: "E:\\source-index-fixture", libraries: sources }), toAssetUrl: (path: string) => path } as unknown as DesktopApi;
  return { api, request, data };
}

it("confirms clearing saved history and deletes every root without running searches", async () => {
  const backend = harness({ nodes: [node(0), node(1), node(2)] });
  render(<App api={backend.api} />);
  await screen.findByRole("button", { name: "删除搜索分支 Search 2" });
  const before = backend.request.mock.calls.filter(([method]) => method === "search").length;
  fireEvent.click(screen.getByRole("button", { name: "清空记录" }));
  expect(backend.request.mock.calls.filter(([method]) => method === "delete_search_node")).toHaveLength(0);
  fireEvent.click(screen.getByRole("button", { name: "确认删除" }));
  await waitFor(() => expect(screen.queryByRole("treeitem")).not.toBeInTheDocument());
  expect(backend.request.mock.calls.filter(([method]) => method === "delete_search_node").map(([, params]) => params?.node_id)).toEqual(["saved-0", "saved-1", "saved-2"]);
  expect(backend.data.nodes).toHaveLength(0);
  expect(backend.request.mock.calls.filter(([method]) => method === "search")).toHaveLength(before);
});
const flush = async () => { await act(async () => {}); };
const openImportPage = () => {
  fireEvent.click(screen.getByRole("button", { name: "库与索引" }));
  fireEvent.click(screen.getByRole("button", { name: "导入 SoundSeeker 索引" }));
};
const showHistoryActions = (title: string) => {
  const history = screen.getByRole("region", { name: "搜索记录" });
  expect(revealHistoryActions(within(history).getByRole("group", { name: `搜索操作 ${title}` }))).toHaveFocus();
  return within(history).getByRole("group", { name: `搜索操作 ${title}` });
};

describe("approved library usability hotfix", () => {
  beforeEach(() => {
    localStorage.clear();
    vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
  });
  afterEach(() => { cleanup(); vi.restoreAllMocks(); localStorage.clear(); });

  it("uses the same Chinese/English labels in the navigator and UCS filter without searching", async () => {
    const backend = harness();
    render(<App api={backend.api} />);
    expect(await screen.findByRole("option", { name: "DOORWood · 木门 (42)" })).toHaveValue("DOORWood");
    fireEvent.click(screen.getByRole("button", { name: "English" }));
    expect(screen.getByRole("option", { name: "DOORWood · Wood (42)" })).toHaveValue("DOORWood");
    expect(backend.request.mock.calls.filter(([method]) => method === "search")).toHaveLength(0);
  });

  it("shares translated result/detail categories and keeps the location available below quick actions", async () => {
    const backend = harness();
    const file = { id: 7, libraryId: "qa", fileName: "qa-door.wav", path: "E:\\qa\\qa-door.wav", parentPath: "E:\\qa", extension: "wav", sizeBytes: 120, score: null, ucsCatid: "DOORWood", ucsCategory: "DOORS", ucsSubcategory: "Wood", description: "Wooden door creak" };
    const normal = backend.request.getMockImplementation()!;
    backend.request.mockImplementation((method, params) => method === "search" ? Promise.resolve({ results: [file], sessionId: "qa-results", total: 1, hasMore: false, elapsedMs: 2, totalIsExact: true }) : normal(method, params));
    render(<App api={backend.api} />);
    await flush();
    fireEvent.click(screen.getByRole("button", { name: /^搜索$/ }));
    const row = await screen.findByRole("button", { name: "选择 qa-door.wav" });
    expect(within(row).getByText("门 › 木门")).toBeVisible();
    fireEvent.click(row);
    const detail = screen.getByRole("complementary", { name: "音效详情" });
    expect(within(detail).getByText("门 › 木门")).toBeVisible();
    const description = within(detail).getByRole("region", { name: "素材描述" });
    expect(within(description).getByText("Wooden door creak")).toBeVisible();
    const locationToggle = within(detail).getByText("文件位置", { selector: "summary" });
    const location = locationToggle.closest("details")!;
    expect(location).not.toHaveAttribute("open");
    fireEvent.click(locationToggle);
    expect(location).toHaveAttribute("open");
    expect(within(location).getByText(file.path)).toBeVisible();
    expect(detail.querySelector(".detail-actions")!.compareDocumentPosition(detail.querySelector(".detail-list")!) & Node.DOCUMENT_POSITION_FOLLOWING).not.toBe(0);
    const count = backend.request.mock.calls.filter(([method]) => method === "search").length;
    fireEvent.click(screen.getByRole("button", { name: "English" }));
    expect(within(row).getByText("DOORS › Wood")).toBeVisible();
    expect(within(detail).getByText("DOORS › Wood")).toBeVisible();
    expect(backend.request.mock.calls.filter(([method]) => method === "search")).toHaveLength(count);
    expect(within(location).getByText(file.path)).toBeVisible();
  });

  it("keeps 32 saved searches in a bounded inline panel above categories without search or persistence side effects", async () => {
    const backend = harness({ nodes: Array.from({ length: 32 }, (_, index) => node(index)) });
    render(<App api={backend.api} />);
    await flush();
    const history = screen.getByRole("region", { name: "搜索记录" });
    expect(history).toBeVisible();
    expect(screen.getByLabelText("搜索历史摘要")).toHaveTextContent("32 条");
    const results = screen.getByRole("region", { name: "搜索结果" });
    expect(within(history).getAllByRole("treeitem")).toHaveLength(32);
    expect(screen.queryByRole("button", { name: "搜索历史 / 搜索树" })).not.toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "搜索历史 / 搜索树" })).not.toBeInTheDocument();
    const navigator = screen.getByRole("complementary", { name: "素材导航" });
    expect(navigator).toContainElement(history);
    expect(history.compareDocumentPosition(within(navigator).getByRole("tablist", { name: "资源浏览方式" })) & Node.DOCUMENT_POSITION_FOLLOWING).not.toBe(0);
    const historyStyle = historyCss.match(/^\.search-history\s*\{([^}]+)\}/m)?.[1] ?? "";
    expect(historyStyle).toMatch(/max-height:\s*200px/);
    expect(historyStyle).toMatch(/overflow:\s*hidden/);
    expect(historyStyle).not.toMatch(/position:\s*(absolute|fixed)/);
    const scrollStyle = historyCss.match(/^\.search-history__scroll\s*\{([^}]+)\}/m)?.[1] ?? "";
    expect(scrollStyle).toMatch(/min-height:\s*0/);
    expect(scrollStyle).toMatch(/overflow-y:\s*auto/);
    expect(scrollStyle).toMatch(/overscroll-behavior:\s*contain/);
    const resourceStyle = workbenchCss.match(/^\.resource-history\s*\{([^}]+)\}/m)?.[1] ?? "";
    expect(resourceStyle).toMatch(/max-height:\s*\d+(?:px|%|vh)/);
    expect(resourceStyle).toMatch(/overflow:\s*hidden/);
    const headingStyle = historyCss.match(/^\.search-history__heading\s*\{([^}]+)\}/m)?.[1] ?? "";
    expect(headingStyle).toMatch(/flex:\s*0 0 auto/);
    fireEvent.click(within(history).getByRole("heading", { name: "搜索记录" }));
    fireEvent.click(screen.getByLabelText("搜索历史摘要"));
    fireEvent.keyDown(history, { key: "Escape" });
    showHistoryActions("Search 31");
    const deleteControl = within(history).getByRole("button", { name: "删除搜索分支 Search 31" });
    deleteControl.focus();
    expect(deleteControl).toHaveFocus();
    expect(screen.getByRole("region", { name: "搜索结果" })).toBe(results);
    expect(within(history).getAllByRole("treeitem")).toHaveLength(32);
    expect(backend.request.mock.calls.filter(([method]) => ["search", "delete_search_node", "save_search_node", "update_search_node"].includes(method))).toHaveLength(0);
  });

  it("supports keyboard row actions and Escape-cancelled rename without hiding history or searching", async () => {
    const backend = harness({ nodes: [node(0)] });
    render(<App api={backend.api} />);
    await flush();
    const user = userEvent.setup();
    screen.getByRole("button", { name: "切换搜索 Search 0" }).focus();
    expect(screen.getByRole("group", { name: "搜索操作 Search 0" })).toBeInTheDocument();
    await user.tab();
    expect(screen.getByRole("button", { name: "恢复搜索 Search 0" })).toHaveFocus();
    await user.tab();
    await user.tab();
    expect(screen.getByRole("button", { name: "重命名搜索 Search 0" })).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(screen.getByRole("textbox", { name: "搜索节点名称 Search 0" })).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(screen.getByRole("button", { name: "重命名搜索 Search 0" })).toHaveFocus();
    expect(screen.queryByRole("textbox", { name: "搜索节点名称 Search 0" })).not.toBeInTheDocument();
    expect(screen.getByRole("region", { name: "搜索记录" })).toBeVisible();
    expect(backend.request.mock.calls.filter(([method]) => method === "search" || method === "update_search_node")).toHaveLength(0);
  });

  it("clicking the permanent history heading and count during startup preserves the pending saved active search restore", async () => {
    const backend = harness({ nodes: [node(0)] });
    const pending = deferred();
    const normalRequest = backend.request.getMockImplementation()!;
    backend.request.mockImplementation((method, params) => method === "list_search_nodes" ? pending.promise : normalRequest(method, params));
    render(<App api={backend.api} />);
    await flush();
    fireEvent.click(screen.getByRole("heading", { name: "搜索记录" }));
    fireEvent.click(screen.getByLabelText("搜索历史摘要"));
    expect(backend.request.mock.calls.filter(([method]) => method === "search")).toHaveLength(0);
    await act(async () => pending.resolve({ version: 1, nodes: backend.data.nodes, activeId: "saved-0", limits: { maxNodes: 32, maxRows: 2000000, maxBytes: 134217728 } }));
    expect(backend.request).toHaveBeenCalledWith("search", { tree_node_id: "saved-0", limit: 200, offset: 0 });
    expect(backend.request.mock.calls.filter(([method]) => method === "search")).toHaveLength(1);
    expect(screen.getByRole("button", { name: "恢复搜索 Search 0" })).toHaveAttribute("aria-current", "page");
  });

  it("preserves an unsaved rename across row-action changes and cancels it without hiding history", async () => {
    const backend = harness({ nodes: [node(0), node(1)] });
    render(<App api={backend.api} />);
    await flush();
    showHistoryActions("Search 0");
    fireEvent.click(screen.getByRole("button", { name: "重命名搜索 Search 0" }));
    fireEvent.change(screen.getByRole("textbox", { name: "搜索节点名称 Search 0" }), { target: { value: "Unsaved draft" } });
    showHistoryActions("Search 1");
    expect(screen.getByRole("textbox", { name: "搜索节点名称 Search 0" })).toBeVisible();
    showHistoryActions("Search 0");
    const draft = screen.getByRole("textbox", { name: "搜索节点名称 Search 0" });
    expect(draft).toHaveValue("Unsaved draft");
    fireEvent.keyDown(draft, { key: "Escape" });
    expect(screen.queryByRole("textbox", { name: "搜索节点名称 Search 0" })).not.toBeInTheDocument();
    expect(screen.getByRole("region", { name: "搜索记录" })).toBeVisible();
    expect(backend.request.mock.calls.filter(([method]) => method === "search" || method === "update_search_node")).toHaveLength(0);
  });

  it("announces load failure inline and keeps explicit reload and delete actions available without searching", async () => {
    const backend = harness({ nodes: [node(0)] });
    const normalRequest = backend.request.getMockImplementation()!;
    let failed = true;
    backend.request.mockImplementation(async (method, params) => { if (method === "list_search_nodes" && failed) throw new Error("fixture unavailable"); return normalRequest(method, params); });
    render(<App api={backend.api} />);
    await flush();
    expect(screen.getByLabelText("搜索历史摘要")).toHaveTextContent("加载失败");
    expect(screen.getByRole("region", { name: "搜索记录" })).toBeVisible();
    expect(screen.getByLabelText("搜索树存储状态")).toHaveTextContent("fixture unavailable");
    failed = false;
    fireEvent.click(screen.getByRole("button", { name: "重试加载搜索树" }));
    await screen.findByRole("group", { name: "搜索操作 Search 0" });
    showHistoryActions("Search 0");
    expect(screen.getByRole("button", { name: "恢复搜索 Search 0" })).toHaveFocus();
    fireEvent.click(screen.getByRole("button", { name: "删除搜索分支 Search 0" }));
    await waitFor(() => expect(screen.queryByRole("treeitem")).not.toBeInTheDocument());
    expect(backend.request).toHaveBeenCalledWith("delete_search_node", { node_id: "saved-0" });
    expect(backend.request.mock.calls.filter(([method]) => method === "list_search_nodes")).toHaveLength(2);
    expect(backend.request.mock.calls.filter(([method]) => method === "search" || method === "save_search_node")).toHaveLength(0);
  });

  it("shows imported counts matched by native source ID, a data directory and check-updates action", async () => {
    const backend = harness({ importedLibraries: [imported] });
    render(<App api={backend.api} />);
    openImportPage();
    const page = screen.getByRole("region", { name: "库与索引工作区" });
    expect(page).toBeVisible();
    expect(screen.queryByRole("dialog", { name: /库与索引/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "搜索结果" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "库与索引" })).toHaveAttribute("aria-current", "page");
    expect(await within(page).findByText("已导入 · 42 条素材 · 40 条向量")).toBeVisible();
    expect(screen.getByRole("button", { name: "检查更新 Source library" })).toBeEnabled();
    expect(screen.queryByRole("button", { name: "导入 Source library" })).not.toBeInTheDocument();
    expect(screen.getByLabelText("当前数据目录")).toHaveTextContent("E:\\owned-profile");
    fireEvent.click(within(page).getByRole("button", { name: "返回搜索" }));
    expect(screen.getByRole("region", { name: "搜索记录" })).toBeVisible();
    expect(backend.request.mock.calls.filter(([method]) => method === "search")).toHaveLength(0);
  });

  it.each(["waiting_for_vectors", "invalid", "incompatible"] as const)("retains imported state while source is %s without allowing unsafe import", async (importState) => {
    render(<App api={harness({ importedLibraries: [imported], sources: [{ ...source, importState }] }).api} />);
    openImportPage();
    expect(await screen.findByText("已导入 · 42 条素材 · 40 条向量")).toBeVisible();
    expect(screen.getByRole("button", { name: "检查更新 Source library" })).toBeDisabled();
  });

  it.each([undefined, [], [{ ...imported, sourceLibraryId: "different", libraryId: source.libraryId }]])("does not infer imported identity from counts or owned library IDs (%j)", async (importedLibraries) => {
    render(<App api={harness({ importedLibraries }).api} />);
    openImportPage();
    await flush();
    expect(screen.getByRole("button", { name: "导入 Source library" })).toBeEnabled();
    expect(screen.queryByRole("button", { name: "检查更新 Source library" })).not.toBeInTheDocument();
  });

  it("still reports known imported generations when the original index is not detected", async () => {
    render(<App api={harness({ importedLibraries: [imported], sources: [] }).api} />);
    openImportPage();
    expect(await screen.findByText("已导入 · 42 条素材 · 40 条向量")).toBeVisible();
    expect(screen.getByText("owned-generation-id")).toBeVisible();
  });

  it.each([true, false])("handles reused=%s while preserving import payload and refresh sequence", async (reused) => {
    const backend = harness({ importedLibraries: [imported] });
    const normalRequest = backend.request.getMockImplementation()!;
    backend.request.mockImplementation(async (method, params) => method === "import_index" ? { files: 42, vectors: 40, reused } : normalRequest(method, params));
    render(<App api={backend.api} />);
    openImportPage();
    const page = screen.getByRole("region", { name: "库与索引工作区" });
    fireEvent.click(await within(page).findByRole("button", { name: "检查更新 Source library" }));
    expect(await within(page).findByText(reused ? /已是最新，无需重复导入/ : "已导入 42 条素材、40 条向量")).toBeVisible();
    await flush();
    expect(backend.request).toHaveBeenCalledWith("import_index", { source: "E:\\source-index-fixture\\libraries\\source-native-id", source_models: "D:\\soundseeker\\models" });
    const methods = backend.request.mock.calls.map(([method]) => method);
    expect(methods.indexOf("health", methods.indexOf("import_index"))).toBeGreaterThan(methods.indexOf("import_index"));
    expect(methods.lastIndexOf("search")).toBeGreaterThan(methods.lastIndexOf("health"));
  });

  it("shows failed imports inside the index page without success, refresh or search side effects", async () => {
    const backend = harness({ importedLibraries: [imported] });
    const normalRequest = backend.request.getMockImplementation()!;
    backend.request.mockImplementation(async (method, params) => {
      if (method === "import_index") throw new Error("fixture import failure");
      return normalRequest(method, params);
    });
    render(<App api={backend.api} />);
    openImportPage();
    const page = screen.getByRole("region", { name: "库与索引工作区" });
    const action = await within(page).findByRole("button", { name: "检查更新 Source library" });
    const healthRequests = backend.request.mock.calls.filter(([method]) => method === "health").length;
    fireEvent.click(action);
    const error = await within(page).findByText(/fixture import failure/);
    expect(error).toBeVisible();
    expect(error).toHaveAttribute("role", "alert");
    expect(action).toBeEnabled();
    expect(within(page).queryByText(/已是最新，无需重复导入/)).not.toBeInTheDocument();
    expect(backend.request).toHaveBeenCalledWith("import_index", { source: "E:\\source-index-fixture\\libraries\\source-native-id", source_models: "D:\\soundseeker\\models" });
    expect(backend.request.mock.calls.filter(([method]) => method === "health")).toHaveLength(healthRequests);
    expect(backend.request.mock.calls.filter(([method]) => method === "search")).toHaveLength(0);
  });

  it("never displays previous API imported identities while replacement health is pending", async () => {
    const old = harness({ importedLibraries: [imported] });
    const view = render(<App api={old.api} />);
    openImportPage();
    await screen.findByRole("button", { name: "检查更新 Source library" });
    const next = harness();
    const pending = deferred();
    const normalRequest = next.request.getMockImplementation()!;
    next.request.mockImplementation((method, params) => method === "health" ? pending.promise : normalRequest(method, params));
    view.rerender(<App api={next.api} />);
    await flush();
    expect(screen.queryByText("已导入 · 42 条素材 · 40 条向量")).not.toBeInTheDocument();
    expect(screen.getByLabelText("当前数据目录")).not.toHaveTextContent("E:\\owned-profile");
    await act(async () => pending.resolve(next.data.health));
  });

  it("ignores import completion from a replaced API without refreshing or searching the new one", async () => {
    const old = harness({ importedLibraries: [imported] });
    const pending = deferred();
    const normalRequest = old.request.getMockImplementation()!;
    old.request.mockImplementation((method, params) => method === "import_index" ? pending.promise : normalRequest(method, params));
    const view = render(<App api={old.api} />);
    openImportPage();
    fireEvent.click(await screen.findByRole("button", { name: "检查更新 Source library" }));
    const next = harness();
    view.rerender(<App api={next.api} />);
    await flush();
    const calls = next.request.mock.calls.length;
    await act(async () => pending.resolve({ files: 42, vectors: 40, reused: true }));
    expect(next.request).toHaveBeenCalledTimes(calls);
    expect(screen.queryByText(/已是最新，无需重复导入/)).not.toBeInTheDocument();
  });
});

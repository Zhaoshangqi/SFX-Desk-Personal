import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import type { AudioFileRecord, LibraryRecord, SavedSearchNode, SearchResponse, SearchTreeResponse } from "./contracts";
import type { DesktopApi } from "./lib/backend";
import type { WorkspaceState } from "./library-workspaces";
import { emptyOrganization } from "./organization-model";

const libraries: LibraryRecord[] = [
  { id: "fixture-boom", name: "Boom fixture", rootPath: "E:\\fixture\\boom", fileCount: 1, failedCount: 0, status: "ready" },
  { id: "fixture-air", name: "Air fixture", rootPath: "E:\\fixture\\air", fileCount: 1, failedCount: 0, status: "ready" },
];
const workspace: WorkspaceState = { activeId: "boom-workspace", workspaces: [{ id: "boom-workspace", name: "Boom", libraryIds: ["fixture-boom"] }] };
const emptyTree: SearchTreeResponse = { version: 1, nodes: [], activeId: null, limits: { maxNodes: 32, maxRows: 2000000, maxBytes: 134217728 } };
const file: AudioFileRecord = { id: 1, libraryId: "fixture-boom", path: "E:\\fixture\\boom\\startup-catalog.wav", parentPath: "E:\\fixture\\boom", fileName: "startup-catalog.wav", extension: "wav", sizeBytes: 10, score: null };
const catalog: SearchResponse = { sessionId: "catalog-session", results: [file], total: 1, totalIsExact: true, hasMore: false, elapsedMs: 1, warning: null };

function deferred<Value>() {
  let resolve!: (value: Value) => void;
  let reject!: (reason: Error) => void;
  const promise = new Promise<Value>((resolveValue, rejectValue) => { resolve = resolveValue; reject = rejectValue; });
  return { promise, resolve, reject };
}

function startupBackend() {
  const pendingLibraries = deferred<LibraryRecord[]>();
  const pendingWorkspace = deferred<WorkspaceState>();
  const pendingTree = deferred<SearchTreeResponse>();
  const pendingSearch = deferred<SearchResponse>();
  const pendingManualSearch = deferred<SearchResponse>();
  const saved = new Map<string, SavedSearchNode>();
  const request = vi.fn(async (method: string, params: Record<string, unknown> = {}): Promise<unknown> => {
    if (method === "list_workspaces") return pendingWorkspace.promise;
    if (method === "list_search_nodes") return pendingTree.promise;
    if (method === "organization") return emptyOrganization;
    if (method === "jobs") return [];
    if (method === "health") return { files: 2, vectors: 0, freeBytes: 0 };
    if (method === "facets") return { categories: [], history: [] };
    if (method === "search_result_facets") return null;
    if (method === "search") return params.query ? pendingManualSearch.promise : pendingSearch.promise;
    if (method === "save_search_node") {
      const node: SavedSearchNode = {
        id: String(params.node_id), parentId: null, title: "全部素材", collapsed: false,
        options: { query: "", mode: "hybrid", sort: "relevance", filters: { libraryIds: ["fixture-boom"] } },
        offset: 0, total: 1, selectedId: null, scrollTop: 0,
        createdAt: "2026-09-11T00:00:00Z", updatedAt: "2026-09-11T00:00:00Z",
      };
      saved.set(node.id, node);
      return node;
    }
    if (method === "update_search_node") return saved.get(String(params.node_id));
    throw new Error(`Unexpected startup request: ${method}`);
  });
  const api: DesktopApi = {
    request: request as DesktopApi["request"],
    listLibraries: vi.fn(() => pendingLibraries.promise),
    chooseLibrary: vi.fn(), scanLibrary: vi.fn(), searchAudio: vi.fn(), inspectSoundSeekerIndex: vi.fn(),
    toAssetUrl: (path) => path,
  };
  const calls = (method: string) => request.mock.calls.filter(([name]) => name === method).map(([, params]) => params);
  const complete = {
    libraries: () => pendingLibraries.resolve(libraries),
    workspace: () => pendingWorkspace.resolve(workspace),
    history: () => pendingTree.resolve(emptyTree),
    search: () => pendingSearch.resolve(catalog),
  };
  return { api, calls, complete, pendingSearch, pendingManualSearch, pendingTree };
}

beforeEach(() => localStorage.clear());

describe("startup catalog with empty history and a persisted nonempty workspace", () => {
  it("reads the first-page cache while workspace loading is still pending", async () => {
    const backend = startupBackend();
    backend.api.startupCatalog = vi.fn(async () => ({ results: [file], total: 1, workspaceSettings: JSON.stringify(workspace) }));
    render(<App api={backend.api} />);
    await waitFor(() => expect(backend.api.startupCatalog).toHaveBeenCalledTimes(1));
    expect(screen.queryByRole("button", { name: "选择 startup-catalog.wav" })).not.toBeInTheDocument();
    await act(async () => { backend.complete.workspace(); backend.complete.history(); });
    expect(screen.getByRole("button", { name: "选择 startup-catalog.wav" })).toBeVisible();
    expect(backend.calls("search")).toHaveLength(0);
  });

  it("shows validated cached rows without waiting for the library listing", async () => {
    const backend = startupBackend();
    backend.api.startupCatalog = vi.fn(async () => ({ results: [file], total: 1, workspaceSettings: JSON.stringify({ version: 1, ...workspace }) }));
    render(<App api={backend.api} />);
    await act(async () => { backend.complete.workspace(); backend.complete.history(); });
    expect(screen.getByRole("button", { name: "选择 startup-catalog.wav" })).toBeVisible();
    expect(backend.calls("search")).toHaveLength(0);
    expect(backend.calls("save_search_node")).toHaveLength(0);
    await act(async () => { backend.complete.libraries(); backend.complete.search(); });
    expect(backend.api.startupCatalog).toHaveBeenCalledTimes(1);
  });

  it("renders cached rows before full search without inventing a result snapshot or history", async () => {
    const backend = startupBackend();
    backend.api.startupCatalog = vi.fn(async () => ({ results: [file], total: 1, workspaceSettings: JSON.stringify({ version: 1, ...workspace }) }));
    render(<App api={backend.api} />);
    await act(async () => { backend.complete.history(); backend.complete.workspace(); backend.complete.libraries(); });
    expect(screen.getByRole("button", { name: "选择 startup-catalog.wav" })).toBeVisible();
    expect(screen.getByText("已显示首批素材，正在准备完整结果")).toBeVisible();
    expect(backend.calls("save_search_node")).toHaveLength(0);
    expect(screen.queryByRole("button", { name: /^下一页$/ })).not.toBeInTheDocument();
    await act(async () => { backend.complete.search(); });
    expect(backend.calls("save_search_node")).toHaveLength(1);
    expect(screen.queryByText("已显示首批素材，正在准备完整结果")).not.toBeInTheDocument();
  });

  it("does not publish an early cache after a search starts before libraries arrive", async () => {
    const backend = startupBackend();
    const pendingCache = deferred<{ results: AudioFileRecord[]; total: number; workspaceSettings: string }>();
    backend.api.startupCatalog = vi.fn(() => pendingCache.promise);
    render(<App api={backend.api} />);
    await act(async () => { backend.complete.workspace(); backend.complete.history(); });
    expect(backend.api.startupCatalog).toHaveBeenCalledTimes(1);
    const query = screen.getByRole("searchbox", { name: "搜索音效" });
    fireEvent.change(query, { target: { value: "弓箭" } });
    fireEvent.submit(query.closest("form")!);
    await waitFor(() => expect(backend.calls("search")).toHaveLength(1));
    await act(async () => { pendingCache.resolve({ results: [file], total: 1, workspaceSettings: JSON.stringify(workspace) }); });
    expect(screen.queryByRole("button", { name: "选择 startup-catalog.wav" })).not.toBeInTheDocument();
    await act(async () => { backend.pendingManualSearch.resolve({ ...catalog, results: [{ ...file, fileName: "bow.wav" }] }); });
    expect(screen.getByRole("button", { name: "选择 bow.wav" })).toBeVisible();
  });

  it.each(["full result", "new search"])("ignores a cache that arrives after %s", async (intervention) => {
    const backend = startupBackend();
    const pendingCache = deferred<{ results: AudioFileRecord[]; total: number; workspaceSettings: string }>();
    backend.api.startupCatalog = vi.fn(() => pendingCache.promise);
    render(<App api={backend.api} />);
    await act(async () => { backend.complete.history(); backend.complete.workspace(); backend.complete.libraries(); });
    if (intervention === "full result") {
      await act(async () => { backend.complete.search(); });
    } else {
      const query = screen.getByRole("searchbox", { name: "搜索音效" });
      fireEvent.change(query, { target: { value: "弓箭" } });
      fireEvent.submit(query.closest("form")!);
      await waitFor(() => expect(backend.calls("search")).toHaveLength(2));
    }
    await act(async () => { pendingCache.resolve({ results: [{ ...file, fileName: "obsolete-cache.wav" }], total: 1, workspaceSettings: JSON.stringify({ version: 1, ...workspace }) }); });
    expect(screen.queryByRole("button", { name: "选择 obsolete-cache.wav" })).not.toBeInTheDocument();
  });

  it("shows the validated first page while restoring a saved all-materials root at offset zero", async () => {
    const backend = startupBackend();
    backend.api.startupCatalog = vi.fn(async () => ({ results: [file], total: 1, workspaceSettings: JSON.stringify({ version: 1, ...workspace }) }));
    render(<App api={backend.api} />);
    await act(async () => {
      backend.complete.workspace();
      backend.pendingTree.resolve({ ...emptyTree, activeId: "saved-catalog", nodes: [{
        id: "saved-catalog", parentId: null, title: "全部素材", options: { query: "", mode: "hybrid", sort: "relevance", filters: { libraryIds: ["fixture-boom"] } },
        offset: 0, total: 1, selectedId: null, scrollTop: 0, collapsed: false, createdAt: "2026-09-11T00:00:00Z", updatedAt: "2026-09-11T00:00:00Z",
      }] });
    });
    await act(async () => { backend.complete.libraries(); });
    expect(screen.getByRole("button", { name: "选择 startup-catalog.wav" })).toBeVisible();
    expect(screen.getByText("已显示首批素材，正在准备完整结果")).toBeVisible();
    await act(async () => { backend.complete.search(); });
    expect(screen.queryByText("已显示首批素材，正在准备完整结果")).not.toBeInTheDocument();
  });

  it.each([null, "wrong workspace", "failure"])("falls back to full browse on a cache %s", async (failure) => {
    const backend = startupBackend();
    backend.api.startupCatalog = vi.fn(async () => {
      if (failure === "failure") throw new Error("cache unavailable");
      return failure === null ? null : { results: [file], total: 1, workspaceSettings: null };
    });
    render(<App api={backend.api} />);
    await act(async () => { backend.complete.history(); backend.complete.workspace(); backend.complete.libraries(); });
    expect(screen.queryByRole("button", { name: "选择 startup-catalog.wav" })).not.toBeInTheDocument();
    await act(async () => { backend.complete.search(); });
    expect(screen.getByRole("button", { name: "选择 startup-catalog.wav" })).toBeVisible();
    expect(screen.queryByText("cache unavailable")).not.toBeInTheDocument();
  });

  it("shows loading rather than an empty catalog while the initial browse is pending", async () => {
    const backend = startupBackend();
    render(<App api={backend.api} />);
    await act(async () => {
      backend.complete.history();
      backend.complete.workspace();
      backend.complete.libraries();
    });
    expect(backend.calls("search")).toHaveLength(1);
    expect(screen.getByLabelText("结果内容 搜索结果")).toHaveAttribute("aria-busy", "true");
    expect(screen.queryByText("准备浏览素材库")).not.toBeInTheDocument();
    expect(screen.queryByText("0 个素材")).not.toBeInTheDocument();
    await act(async () => { backend.complete.search(); });
    expect(screen.getByRole("button", { name: "选择 startup-catalog.wav" })).toBeVisible();
    expect(screen.getByLabelText("结果内容 搜索结果")).toHaveAttribute("aria-busy", "false");
  });

  it("reports a failed initial browse as unfinished rather than ready or zero results", async () => {
    const backend = startupBackend();
    render(<App api={backend.api} />);
    await act(async () => {
      backend.complete.history();
      backend.complete.workspace();
      backend.complete.libraries();
    });
    await act(async () => { backend.pendingSearch.reject(new Error("fixture catalog unavailable")); });
    expect(screen.getByText("检索未完成")).toBeVisible();
    expect(screen.getByText("fixture catalog unavailable")).toBeVisible();
    expect(screen.queryByText("准备浏览素材库")).not.toBeInTheDocument();
    expect(screen.getByLabelText("结果内容 搜索结果")).toHaveAttribute("aria-busy", "false");
  });

  it("does not clear a newer search loading state when an obsolete startup browse finishes", async () => {
    const backend = startupBackend();
    render(<App api={backend.api} />);
    await act(async () => {
      backend.complete.history();
      backend.complete.workspace();
      backend.complete.libraries();
    });
    const query = screen.getByRole("searchbox", { name: "搜索音效" });
    fireEvent.change(query, { target: { value: "弓箭" } });
    fireEvent.submit(query.closest("form")!);
    await waitFor(() => expect(backend.calls("search")).toHaveLength(2));
    await act(async () => { backend.complete.search(); });
    expect(screen.getByLabelText("结果内容 搜索结果")).toHaveAttribute("aria-busy", "true");
    expect(screen.queryByRole("button", { name: "选择 startup-catalog.wav" })).not.toBeInTheDocument();
    await act(async () => { backend.pendingManualSearch.resolve({ ...catalog, results: [{ ...file, fileName: "bow.wav" }] }); });
    expect(screen.getByRole("button", { name: "选择 bow.wav" })).toBeVisible();
    expect(screen.getByLabelText("结果内容 搜索结果")).toHaveAttribute("aria-busy", "false");
  });

  it.each([
    ["history", "libraries", "workspace", "search"],
    ["history", "workspace", "libraries", "search"],
    ["libraries", "history", "workspace", "search"],
    ["workspace", "history", "libraries", "search"],
    ["libraries", "workspace", "history", "search"],
    ["workspace", "libraries", "history", "search"],
    ["libraries", "workspace", "search", "history"],
    ["workspace", "libraries", "search", "history"],
  ] as const)("shows the catalog when responses finish %s -> %s -> %s -> %s", async (...order) => {
    const backend = startupBackend();
    render(<App api={backend.api} />);
    await waitFor(() => {
      expect(backend.calls("list_workspaces")).toHaveLength(1);
      expect(backend.calls("list_search_nodes")).toHaveLength(1);
      expect(backend.api.listLibraries).toHaveBeenCalledTimes(1);
    });
    for (const step of order) {
      if (step === "search") {
        expect(backend.calls("search")).toEqual([{ query: "", filters: { libraryIds: ["fixture-boom"] } }]);
      }
      await act(async () => { backend.complete[step](); });
      if (step === "search") {
        expect(screen.queryByRole("button", { name: "选择 startup-catalog.wav" })).toBeVisible();
      }
    }
    expect(screen.getByRole("combobox", { name: "搜索工作区" })).toHaveValue("boom-workspace");
    expect(screen.queryByRole("button", { name: "选择 startup-catalog.wav" })).toBeVisible();
    expect(backend.calls("search")).toHaveLength(1);
    expect(backend.calls("save_search_node")).toHaveLength(1);
    expect(backend.api.inspectSoundSeekerIndex).not.toHaveBeenCalled();
  });

  it("does not discard the initial catalog when the search box is clicked without editing or submitting while its search is pending", async () => {
    const backend = startupBackend();
    render(<App api={backend.api} />);
    await act(async () => {
      backend.complete.history();
      backend.complete.workspace();
      backend.complete.libraries();
    });
    expect(backend.calls("search")).toEqual([{ query: "", filters: { libraryIds: ["fixture-boom"] } }]);
    fireEvent.click(screen.getByRole("searchbox", { name: "搜索音效" }));
    expect(screen.getByRole("searchbox", { name: "搜索音效" })).toHaveValue("");
    expect(backend.calls("search")).toHaveLength(1);
    await act(async () => { backend.complete.search(); });
    expect(screen.queryByRole("button", { name: "选择 startup-catalog.wav" })).toBeInTheDocument();
  });

  it.each(["before libraries", "while browsing"])("shows the startup catalog without replacing an unsubmitted query draft %s", async (timing) => {
    const backend = startupBackend();
    render(<App api={backend.api} />);
    await act(async () => {
      backend.complete.history();
      backend.complete.workspace();
      if (timing === "while browsing") backend.complete.libraries();
    });
    fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: "弓箭" } });
    await act(async () => { backend.complete.libraries(); });
    expect(backend.calls("search")).toHaveLength(1);
    await act(async () => { backend.complete.search(); });
    expect(screen.queryByRole("button", { name: "选择 startup-catalog.wav" })).toBeInTheDocument();
    expect(screen.getByRole("searchbox", { name: "搜索音效" })).toHaveValue("弓箭");
    expect(backend.calls("search")[0]?.query).toBe("");
  });
});

import { StrictMode } from "react";
import { act, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import WorkspaceManager, { type WorkspaceManagerProps } from "./WorkspaceManager";
import { useLibraryWorkspaces, type LibraryWorkspacesApi, type WorkspaceState } from "./library-workspaces";

const empty: WorkspaceState = { workspaces: [], activeId: null };
const initial: WorkspaceState = {
  workspaces: [{ id: "doors", name: "门声", libraryIds: ["wood"] }, { id: "empty", name: "空组", libraryIds: [] }],
  activeId: "doors",
};
const changed: WorkspaceState = {
  workspaces: [{ id: "doors", name: "新门声", libraryIds: ["metal"] }],
  activeId: "doors",
};
const libraries = [
  { id: "wood", name: "木门库", rootPath: "E:\\fixtures\\wood", fileCount: 3, failedCount: 0, status: "ready" },
  { id: "metal", name: "金属库", rootPath: "E:\\fixtures\\metal", fileCount: 5, failedCount: 0, status: "ready" },
];

function deferred<Value>() {
  let resolve!: (value: Value) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<Value>((resolvePromise, rejectPromise) => { resolve = resolvePromise; reject = rejectPromise; });
  return { promise, resolve, reject };
}

function apiWith(request = vi.fn().mockResolvedValue(initial)) {
  return { api: { request } as LibraryWorkspacesApi, request };
}

describe("useLibraryWorkspaces", () => {
  it("coalesces startup callers with the automatic load and exposes the active group", async () => {
    const loading = deferred<WorkspaceState>();
    const { api, request } = apiWith(vi.fn().mockReturnValue(loading.promise));
    const { result } = renderHook(() => useLibraryWorkspaces(api, "owner"));
    let first!: Promise<WorkspaceState>;
    let second!: Promise<WorkspaceState>;
    act(() => { first = result.current.ensureReady(); second = result.current.ensureReady(); });
    expect(first).toBe(second);
    expect(result.current.pending).toBe(true);
    expect(result.current.ready).toBe(false);
    expect(result.current.activeGroup).toBeNull();
    await act(async () => { loading.resolve(initial); expect(await first).toEqual(initial); });
    expect(request).toHaveBeenCalledExactlyOnceWith("list_workspaces");
    expect(result.current.state).toEqual(initial);
    expect(result.current.ready).toBe(true);
    expect(result.current.pending).toBe(false);
    expect(result.current.activeGroup).toEqual(initial.workspaces[0]);
    await expect(result.current.ensureReady()).resolves.toEqual(initial);
    expect(request).toHaveBeenCalledTimes(1);
  });

  it("coalesces the StrictMode effect replay without dropping its result", async () => {
    const loading = deferred<WorkspaceState>();
    const { api, request } = apiWith(vi.fn().mockReturnValue(loading.promise));
    const { result } = renderHook(() => useLibraryWorkspaces(api, "owner"), { wrapper: StrictMode });
    await act(async () => { loading.resolve(initial); await result.current.ensureReady(); });
    expect(request).toHaveBeenCalledTimes(1);
    expect(result.current.ready).toBe(true);
  });

  it("keeps startup and action functions stable while old render closures read the latest committed state", async () => {
    const { api, request } = apiWith(vi.fn().mockResolvedValueOnce(initial).mockResolvedValueOnce(changed).mockResolvedValueOnce(empty));
    const owner = {};
    const view = renderHook(({ owner }) => useLibraryWorkspaces(api, owner), { initialProps: { owner } });
    const firstRender = view.result.current;
    await waitFor(() => expect(view.result.current.ready).toBe(true));
    for (const method of ["ensureReady", "save", "remove", "select", "retry"] as const) expect(view.result.current[method]).toBe(firstRender[method]);
    await act(async () => {
      expect(await firstRender.ensureReady()).toEqual(initial);
      expect(await firstRender.save({ id: "doors", name: "新门声", library_ids: ["metal"] })).toEqual(changed);
      expect(await firstRender.ensureReady()).toEqual(changed);
    });
    expect(view.result.current.ensureReady).toBe(firstRender.ensureReady);
    expect(view.result.current.busy).toBe(view.result.current.pending);
    expect(request).toHaveBeenCalledTimes(2);
    view.rerender({ owner: {} });
    expect(view.result.current.ensureReady).not.toBe(firstRender.ensureReady);
    await act(async () => { await view.result.current.ensureReady(); });
  });

  it("snapshots save arguments before dispatch and keeps missing memberships until the server removes them", async () => {
    const initialMissing = { workspaces: [{ id: "doors", name: "门声", libraryIds: ["wood", "missing"] }], activeId: "doors" };
    const { api, request } = apiWith(vi.fn().mockResolvedValueOnce(initialMissing).mockResolvedValueOnce(initial));
    const { result } = renderHook(() => useLibraryWorkspaces(api, "owner"));
    await waitFor(() => expect(result.current.ready).toBe(true));
    expect(result.current.activeGroup?.libraryIds).toEqual(["wood", "missing"]);
    const input = { id: "doors", name: "门声", library_ids: ["wood", "missing"] };
    await act(async () => {
      const saved = result.current.save(input);
      input.library_ids.push("later-edit");
      expect(await saved).toEqual(initial);
    });
    expect(request).toHaveBeenLastCalledWith("save_workspace", { id: "doors", name: "门声", library_ids: ["wood", "missing"] });
    expect(result.current.activeGroup?.libraryIds).toEqual(["wood"]);
  });

  it("records a synchronous API failure and retries rather than silently accepting legacy fallback", async () => {
    const { api } = apiWith(vi.fn().mockImplementationOnce(() => { throw new Error("sync failure"); }).mockResolvedValue(initial));
    const { result } = renderHook(() => useLibraryWorkspaces(api, "owner"));
    await waitFor(() => expect(result.current.error).toBe("sync failure"));
    expect(result.current.ready).toBe(false);
    await act(async () => { expect(await result.current.retry()).toEqual(initial); });
    expect(result.current.error).toBeNull();
  });

  it.each([undefined, null, {}])("falls back to empty state for a legacy API: %s", async (api) => {
    const { result } = renderHook(() => useLibraryWorkspaces(api, "owner"));
    await waitFor(() => expect(result.current.ready).toBe(true));
    expect(result.current.state).toEqual(empty);
    expect(result.current.error).toBeNull();
    await act(async () => {
      await expect(result.current.save({ name: "新组", library_ids: [] })).rejects.toThrow(/不支持/);
    });
  });

  it("accepts only a null list response as the legacy empty fallback", async () => {
    const { api } = apiWith(vi.fn().mockResolvedValue(null));
    const { result } = renderHook(() => useLibraryWorkspaces(api, "owner"));
    await waitFor(() => expect(result.current.ready).toBe(true));
    expect(result.current.state).toEqual(empty);
  });

  it("fails closed on a real load error, rejects startup, and retries with one shared promise", async () => {
    const loading = deferred<WorkspaceState>();
    const { api, request } = apiWith(vi.fn().mockReturnValueOnce(loading.promise).mockResolvedValue(initial));
    const { result } = renderHook(() => useLibraryWorkspaces(api, "owner"));
    const startup = result.current.ensureReady();
    const rejected = expect(startup).rejects.toThrow("offline");
    await act(async () => { loading.reject(new Error("offline")); await rejected; });
    expect(result.current.ready).toBe(false);
    expect(result.current.pending).toBe(false);
    expect(result.current.error).toBe("offline");
    expect(result.current.activeGroup).toBeNull();
    await act(async () => {
      const retry = result.current.retry();
      expect(result.current.ensureReady()).toBe(retry);
      expect(result.current.retry()).toBe(retry);
      expect(await retry).toEqual(initial);
    });
    expect(request).toHaveBeenCalledTimes(2);
    expect(result.current.error).toBeNull();
    expect(result.current.ready).toBe(true);
  });

  it.each([
    undefined,
    {},
    { workspaces: [], activeId: "missing" },
    { workspaces: [{ id: "doors", name: "门", libraryIds: "wood" }], activeId: "doors" },
    { workspaces: [{ id: "doors", name: "门", libraryIds: [1] }], activeId: "doors" },
    { workspaces: [initial.workspaces[0], initial.workspaces[0]], activeId: null },
  ])("rejects malformed state without widening scope: %j", async (response) => {
    const { api } = apiWith(vi.fn().mockResolvedValue(response));
    const { result } = renderHook(() => useLibraryWorkspaces(api, "owner"));
    await waitFor(() => expect(result.current.error).toMatch(/工作区.*无效/));
    expect(result.current.ready).toBe(false);
    expect(result.current.state).toEqual(empty);
  });

  it.each(["owner", "api"])("invalidates an old load and saved methods when %s is replaced", async (replacement) => {
    const oldLoad = deferred<WorkspaceState>();
    const newLoad = deferred<WorkspaceState>();
    const first = apiWith(vi.fn().mockReturnValueOnce(oldLoad.promise).mockReturnValue(newLoad.promise));
    const second = apiWith(vi.fn().mockReturnValue(newLoad.promise));
    const view = renderHook(({ api, owner }) => useLibraryWorkspaces(api, owner), { initialProps: { api: first.api, owner: "first" } });
    const staleMethods = view.result.current;
    const oldStartup = staleMethods.ensureReady();
    const rejected = expect(oldStartup).rejects.toThrow(/失效/);
    await waitFor(() => expect(first.request).toHaveBeenCalledTimes(1));
    view.rerender({ api: replacement === "api" ? second.api : first.api, owner: replacement === "owner" ? "second" : "first" });
    expect(view.result.current.state).toEqual(empty);
    expect(view.result.current.ready).toBe(false);
    await act(async () => { oldLoad.resolve(initial); await rejected; });
    expect(view.result.current.pending).toBe(true);
    expect(view.result.current.error).toBeNull();
    await expect(staleMethods.select(null)).rejects.toThrow(/失效/);
    await act(async () => { newLoad.resolve(changed); await view.result.current.ensureReady(); });
    expect(view.result.current.state).toEqual(changed);
  });

  it("rejects late load failure after unmount without accepting further calls", async () => {
    const loading = deferred<WorkspaceState>();
    const { api, request } = apiWith(vi.fn().mockReturnValue(loading.promise));
    const view = renderHook(() => useLibraryWorkspaces(api, "owner"));
    const methods = view.result.current;
    const startup = methods.ensureReady();
    const rejected = expect(startup).rejects.toThrow(/失效/);
    await waitFor(() => expect(request).toHaveBeenCalledTimes(1));
    view.unmount();
    loading.reject(new Error("late offline"));
    await rejected;
    await expect(methods.retry()).rejects.toThrow(/失效/);
    expect(request).toHaveBeenCalledTimes(1);
  });

  it("returns authoritative save state, shares duplicates, and blocks competing operations", async () => {
    const saving = deferred<WorkspaceState>();
    const { api, request } = apiWith(vi.fn().mockResolvedValueOnce(initial).mockReturnValue(saving.promise));
    const { result } = renderHook(() => useLibraryWorkspaces(api, "owner"));
    await waitFor(() => expect(result.current.ready).toBe(true));
    const input = { id: "doors", name: "新门声", library_ids: ["metal"] };
    let saved!: Promise<WorkspaceState>;
    await act(async () => {
      saved = result.current.save(input);
      expect(result.current.save({ ...input, library_ids: ["metal"] })).toBe(saved);
      expect(result.current.ensureReady()).toBe(saved);
      await expect(result.current.remove("doors")).rejects.toThrow(/进行中/);
      await expect(result.current.save({ ...input, name: "不同" })).rejects.toThrow(/进行中/);
    });
    expect(result.current.pending).toBe(true);
    expect(request).toHaveBeenCalledTimes(2);
    expect(request).toHaveBeenLastCalledWith("save_workspace", input);
    await act(async () => { saving.resolve(changed); expect(await saved).toEqual(changed); });
    expect(result.current.state).toEqual(changed);
    expect(result.current.activeGroup?.libraryIds).toEqual(["metal"]);
    expect(result.current.pending).toBe(false);
  });

  it("saves an explicitly empty group without selecting it implicitly", async () => {
    const created: WorkspaceState = { workspaces: [{ id: "new", name: "空", libraryIds: [] }], activeId: null };
    const { api, request } = apiWith(vi.fn().mockResolvedValueOnce(empty).mockResolvedValue(created));
    const { result } = renderHook(() => useLibraryWorkspaces(api, "owner"));
    await waitFor(() => expect(result.current.ready).toBe(true));
    await act(async () => { expect(await result.current.save({ name: "空", library_ids: [] })).toEqual(created); });
    expect(request).toHaveBeenLastCalledWith("save_workspace", { name: "空", library_ids: [] });
    expect(result.current.activeGroup).toBeNull();
    expect(request).toHaveBeenCalledTimes(2);
  });

  it("selects empty and all-library scopes distinctly, then returns deletion state", async () => {
    const emptySelected = { ...initial, activeId: "empty" };
    const allSelected = { ...initial, activeId: null };
    const { api, request } = apiWith(vi.fn().mockResolvedValueOnce(initial).mockResolvedValueOnce(emptySelected).mockResolvedValueOnce(allSelected).mockResolvedValueOnce(empty));
    const { result } = renderHook(() => useLibraryWorkspaces(api, "owner"));
    await waitFor(() => expect(result.current.ready).toBe(true));
    await act(async () => { expect(await result.current.select("empty")).toEqual(emptySelected); });
    expect(result.current.activeGroup?.libraryIds).toEqual([]);
    expect(request).toHaveBeenLastCalledWith("select_workspace", { workspace_id: "empty" });
    await act(async () => { expect(await result.current.select(null)).toEqual(allSelected); });
    expect(result.current.activeGroup).toBeNull();
    expect(request).toHaveBeenLastCalledWith("select_workspace", { workspace_id: null });
    await act(async () => { expect(await result.current.remove("doors")).toEqual(empty); });
    expect(request).toHaveBeenLastCalledWith("delete_workspace", { workspace_id: "doors" });
  });

  it.each(["reject", "null"])("exposes mutation %s failure to the caller and state until a successful retry", async (failure) => {
    const saving = deferred<WorkspaceState | null>();
    const { api, request } = apiWith(vi.fn().mockResolvedValueOnce(initial).mockReturnValueOnce(saving.promise).mockResolvedValue(changed));
    const { result } = renderHook(() => useLibraryWorkspaces(api, "owner"));
    await waitFor(() => expect(result.current.ready).toBe(true));
    let rejected!: Promise<unknown>;
    act(() => { rejected = expect(result.current.save({ name: "新", library_ids: [] })).rejects.toThrow(failure === "reject" ? "save failed" : /无效/); });
    await act(async () => { if (failure === "reject") saving.reject(new Error("save failed")); else saving.resolve(null); await rejected; });
    expect(result.current.error).toBeTruthy();
    expect(result.current.ready).toBe(false);
    expect(result.current.activeGroup).toBeNull();
    expect(result.current.pending).toBe(false);
    expect(result.current.state).toEqual(initial);
    await expect(result.current.select(null)).rejects.toThrow(/重试/);
    expect(request).toHaveBeenCalledTimes(2);
    await act(async () => { expect(await result.current.retry()).toEqual(changed); });
    expect(result.current.ready).toBe(true);
    expect(result.current.error).toBeNull();
  });

  it.each(["replace", "unmount"])("rejects a deferred save after %s instead of returning stale success", async (ending) => {
    const saving = deferred<WorkspaceState>();
    const loading = deferred<WorkspaceState>();
    const { api, request } = apiWith(vi.fn().mockResolvedValueOnce(initial).mockReturnValueOnce(saving.promise).mockReturnValueOnce(loading.promise));
    const view = renderHook(({ owner }) => useLibraryWorkspaces(api, owner), { initialProps: { owner: "first" } });
    await waitFor(() => expect(view.result.current.ready).toBe(true));
    let rejected!: Promise<unknown>;
    act(() => { rejected = expect(view.result.current.save({ id: "doors", name: "旧请求", library_ids: [] })).rejects.toThrow(/失效/); });
    await waitFor(() => expect(request).toHaveBeenCalledTimes(2));
    if (ending === "replace") view.rerender({ owner: "second" }); else view.unmount();
    await act(async () => { saving.resolve(changed); await rejected; });
    if (ending === "replace") {
      expect(view.result.current.pending).toBe(true);
      expect(view.result.current.error).toBeNull();
      await act(async () => { loading.resolve(empty); await view.result.current.ensureReady(); });
      expect(view.result.current.state).toEqual(empty);
    }
  });

  it.each(["remove", "select"] as const)("propagates a deferred %s error without widening to all libraries", async (method) => {
    const mutation = deferred<WorkspaceState>();
    const { api } = apiWith(vi.fn().mockResolvedValueOnce(initial).mockReturnValueOnce(mutation.promise));
    const { result } = renderHook(() => useLibraryWorkspaces(api, "owner"));
    await waitFor(() => expect(result.current.ready).toBe(true));
    let rejected!: Promise<unknown>;
    act(() => { rejected = expect(result.current[method]("doors")).rejects.toThrow("mutation failed"); });
    await act(async () => { mutation.reject(new Error("mutation failed")); await rejected; });
    expect(result.current.error).toBe("mutation failed");
    expect(result.current.ready).toBe(false);
    expect(result.current.state.activeId).toBe("doors");
  });

  it("does not publish an old owner rejection over a ready replacement owner", async () => {
    const oldLoad = deferred<WorkspaceState>();
    const { api, request } = apiWith(vi.fn().mockReturnValueOnce(oldLoad.promise).mockResolvedValueOnce(changed));
    const view = renderHook(({ owner }) => useLibraryWorkspaces(api, owner), { initialProps: { owner: "first" } });
    const rejected = expect(view.result.current.ensureReady()).rejects.toThrow(/失效/);
    await waitFor(() => expect(request).toHaveBeenCalledTimes(1));
    view.rerender({ owner: "second" });
    await waitFor(() => expect(view.result.current.ready).toBe(true));
    await act(async () => { oldLoad.reject(new Error("old failure")); await rejected; });
    expect(view.result.current.state).toEqual(changed);
    expect(view.result.current.error).toBeNull();
    expect(view.result.current.busy).toBe(false);
  });
});

function managerProps(overrides: Partial<WorkspaceManagerProps> = {}): WorkspaceManagerProps {
  return { state: initial, libraries, busy: false, error: null, onSave: vi.fn().mockResolvedValue(initial), onDelete: vi.fn().mockResolvedValue(empty), onSelect: vi.fn().mockResolvedValue(initial), onRetry: vi.fn().mockResolvedValue(initial), ...overrides };
}

describe("WorkspaceManager", () => {
  it("shows an editor, group counts, membership checkboxes, and explicit scope selection", async () => {
    const props = managerProps();
    render(<WorkspaceManager {...props} />);
    expect(screen.getByRole("heading", { name: "工作区（2）" })).toBeVisible();
    expect(screen.getByRole("textbox", { name: "工作区名称" })).toHaveValue("门声");
    expect(screen.getByRole("checkbox", { name: "木门库" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "金属库" })).not.toBeChecked();
    expect(screen.getByRole("button", { name: /选择工作区 门声/ })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: /选择工作区 空组/ })).toHaveTextContent("0 个素材库");
    fireEvent.click(screen.getByRole("button", { name: /选择工作区 空组/ }));
    await waitFor(() => expect(props.onSelect).toHaveBeenCalledExactlyOnceWith("empty"));
    await waitFor(() => expect(screen.getByRole("button", { name: "全部素材库" })).toBeEnabled());
    fireEvent.click(screen.getByRole("button", { name: "全部素材库" }));
    await waitFor(() => expect(props.onSelect).toHaveBeenLastCalledWith(null));
  });

  it("creates a valid zero-library group with explicit zero-search text and no implicit selection", async () => {
    const props = managerProps({ libraries: [] });
    render(<WorkspaceManager {...props} />);
    fireEvent.click(screen.getByRole("button", { name: "新建工作区" }));
    expect(screen.getByRole("button", { name: "创建工作区" })).toBeDisabled();
    expect(screen.getByText(/尚无素材库/)).toBeVisible();
    expect(screen.getByText(/空工作区.*搜索结果为 0/)).toBeVisible();
    fireEvent.change(screen.getByRole("textbox", { name: "工作区名称" }), { target: { value: "  空白工程  " } });
    fireEvent.click(screen.getByRole("button", { name: "创建工作区" }));
    await waitFor(() => expect(props.onSave).toHaveBeenCalledExactlyOnceWith({ name: "空白工程", library_ids: [] }));
    expect(props.onSelect).not.toHaveBeenCalled();
  });

  it("edits selected membership, shows missing IDs, and preserves them unless explicitly unchecked", async () => {
    const state = { workspaces: [{ id: "doors", name: "门声", libraryIds: ["wood", "removed"] }], activeId: "doors" };
    const props = managerProps({ state, onSave: vi.fn().mockResolvedValue(state) });
    render(<WorkspaceManager {...props} />);
    expect(screen.getByRole("checkbox", { name: /缺失素材库（removed）/ })).toBeChecked();
    fireEvent.click(screen.getByRole("checkbox", { name: "金属库" }));
    fireEvent.click(screen.getByRole("button", { name: "保存工作区" }));
    await waitFor(() => expect(props.onSave).toHaveBeenCalledExactlyOnceWith({ id: "doors", name: "门声", library_ids: ["wood", "removed", "metal"] }));
  });

  it("accepts a server-stripped membership after an unchanged save and allows explicit removal", async () => {
    const state = { workspaces: [{ id: "doors", name: "门声", libraryIds: ["wood", "missing"] }], activeId: "doors" };
    const props = managerProps({ state });
    render(<WorkspaceManager {...props} />);
    fireEvent.click(screen.getByRole("button", { name: "保存工作区" }));
    await waitFor(() => expect(screen.queryByRole("checkbox", { name: /缺失素材库/ })).not.toBeInTheDocument());
    expect(screen.getByRole("checkbox", { name: "木门库" })).toBeChecked();
    fireEvent.click(screen.getByRole("checkbox", { name: "木门库" }));
    fireEvent.click(screen.getByRole("button", { name: "保存工作区" }));
    await waitFor(() => expect(props.onSave).toHaveBeenLastCalledWith({ id: "doors", name: "门声", library_ids: [] }));
  });

  it("removes a missing membership only after its checkbox is unchecked", async () => {
    const state = { workspaces: [{ id: "doors", name: "门声", libraryIds: ["wood", "missing"] }], activeId: "doors" };
    const props = managerProps({ state });
    render(<WorkspaceManager {...props} />);
    fireEvent.click(screen.getByRole("checkbox", { name: /缺失素材库（missing）/ }));
    fireEvent.click(screen.getByRole("button", { name: "保存工作区" }));
    await waitFor(() => expect(props.onSave).toHaveBeenCalledExactlyOnceWith({ id: "doors", name: "门声", library_ids: ["wood"] }));
  });

  it("preserves a new-group draft changed during a deferred create", async () => {
    const saving = deferred<WorkspaceState>();
    const props = managerProps({ state: empty, onSave: vi.fn().mockReturnValue(saving.promise) });
    const view = render(<WorkspaceManager {...props} />);
    fireEvent.change(screen.getByRole("textbox", { name: "工作区名称" }), { target: { value: "提交的组" } });
    fireEvent.click(screen.getByRole("button", { name: "创建工作区" }));
    fireEvent.change(screen.getByRole("textbox", { name: "工作区名称" }), { target: { value: "未提交的新名称" } });
    const created = { workspaces: [{ id: "created", name: "提交的组", libraryIds: [] }], activeId: null };
    await act(async () => { saving.resolve(created); });
    view.rerender(<WorkspaceManager {...props} state={created} />);
    expect(screen.getByRole("textbox", { name: "工作区名称" })).toHaveValue("未提交的新名称");
    expect(props.onSelect).not.toHaveBeenCalled();
  });

  it.each(["onDelete", "onSelect"] as const)("handles a deferred %s failure without an unhandled rejection", async (callback) => {
    const action = deferred<WorkspaceState>();
    const props = managerProps({ [callback]: vi.fn().mockReturnValue(action.promise) });
    render(<WorkspaceManager {...props} />);
    fireEvent.click(screen.getByRole("button", { name: callback === "onDelete" ? "删除工作区" : "全部素材库" }));
    await act(async () => { action.reject(new Error("操作失败")); });
    expect(screen.getByRole("alert")).toHaveTextContent("操作失败");
    expect(screen.getByRole("button", { name: "保存工作区" })).toBeEnabled();
  });

  it("deletes directly while explaining that neither audio nor libraries are deleted", async () => {
    const deleting = deferred<WorkspaceState>();
    const props = managerProps({ onDelete: vi.fn().mockReturnValue(deleting.promise) });
    render(<WorkspaceManager {...props} />);
    expect(screen.getByText(/仅删除工作区分组.*不会删除音频文件或素材库/)).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "删除工作区" }));
    fireEvent.click(screen.getByRole("button", { name: "删除工作区" }));
    expect(props.onDelete).toHaveBeenCalledExactlyOnceWith("doors");
    expect(screen.getByRole("button", { name: "新建工作区" })).toBeDisabled();
    await act(async () => { deleting.resolve(empty); });
  });

  it("preserves edits typed during a deferred save and prevents duplicate form submission", async () => {
    const saving = deferred<WorkspaceState>();
    const props = managerProps({ onSave: vi.fn().mockReturnValue(saving.promise) });
    const view = render(<WorkspaceManager {...props} />);
    fireEvent.change(screen.getByRole("textbox", { name: "工作区名称" }), { target: { value: "已提交名称" } });
    fireEvent.submit(screen.getByRole("form", { name: "工作区编辑器" }));
    fireEvent.submit(screen.getByRole("form", { name: "工作区编辑器" }));
    expect(props.onSave).toHaveBeenCalledTimes(1);
    fireEvent.change(screen.getByRole("textbox", { name: "工作区名称" }), { target: { value: "继续编辑" } });
    fireEvent.click(screen.getByRole("checkbox", { name: "金属库" }));
    await act(async () => { saving.resolve(changed); });
    view.rerender(<WorkspaceManager {...props} state={changed} />);
    expect(screen.getByRole("textbox", { name: "工作区名称" })).toHaveValue("继续编辑");
    expect(screen.getByRole("checkbox", { name: "木门库" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "金属库" })).toBeChecked();
  });

  it("surfaces rejected and synchronous callbacks, preserves the draft, and handles retry rejection", async () => {
    const props = managerProps({ onSave: vi.fn().mockRejectedValue(new Error("保存失败")), onRetry: vi.fn(() => { throw new Error("重试失败"); }) });
    render(<WorkspaceManager {...props} />);
    fireEvent.change(screen.getByRole("textbox", { name: "工作区名称" }), { target: { value: "不要丢失" } });
    fireEvent.click(screen.getByRole("button", { name: "保存工作区" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("保存失败");
    expect(screen.getByRole("textbox", { name: "工作区名称" })).toHaveValue("不要丢失");
    fireEvent.click(screen.getByRole("button", { name: "重试读取工作区" }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("重试失败"));
    expect(props.onRetry).toHaveBeenCalledTimes(1);
  });

  it("disables actions while externally busy and exposes a parent load error with retry", async () => {
    const props = managerProps({ busy: true, error: "读取失败" });
    const view = render(<WorkspaceManager {...props} />);
    for (const button of screen.getAllByRole("button")) expect(button).toBeDisabled();
    fireEvent.submit(screen.getByRole("form", { name: "工作区编辑器" }));
    expect(props.onSave).not.toHaveBeenCalled();
    view.rerender(<WorkspaceManager {...props} busy={false} />);
    fireEvent.click(screen.getByRole("button", { name: "重试读取工作区" }));
    await waitFor(() => expect(props.onRetry).toHaveBeenCalledTimes(1));
  });

  it("refreshes the selected editor without letting a previous save overwrite the new group", async () => {
    const saving = deferred<WorkspaceState>();
    const props = managerProps({ onSave: vi.fn().mockReturnValue(saving.promise) });
    const view = render(<WorkspaceManager {...props} />);
    fireEvent.click(screen.getByRole("button", { name: "保存工作区" }));
    view.rerender(<WorkspaceManager {...props} state={{ ...initial, activeId: "empty" }} />);
    expect(screen.getByRole("textbox", { name: "工作区名称" })).toHaveValue("空组");
    await act(async () => { saving.resolve(changed); });
    expect(screen.getByRole("textbox", { name: "工作区名称" })).toHaveValue("空组");
    expect(screen.getByText(/空工作区.*搜索结果为 0/)).toBeVisible();
  });

  it("consumes a late UI rejection after unmount without firing selection", async () => {
    const saving = deferred<WorkspaceState>();
    const props = managerProps({ onSave: vi.fn().mockReturnValue(saving.promise) });
    const view = render(<WorkspaceManager {...props} />);
    fireEvent.click(screen.getByRole("button", { name: "保存工作区" }));
    view.unmount();
    await act(async () => { saving.reject(new Error("late failure")); });
    expect(props.onSelect).not.toHaveBeenCalled();
  });
});

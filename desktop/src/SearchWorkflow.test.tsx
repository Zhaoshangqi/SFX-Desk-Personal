import { historyAction, revealHistoryActions } from "./test/history-actions";
import { act, cleanup, fireEvent, screen, waitFor } from "@testing-library/react";
import { renderWithHistory as render } from "./test/render-with-history";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import type { DesktopApi } from "./lib/backend";
import type { AudioFileRecord, LibraryRecord, SearchResponse } from "./contracts";
import type { RequestScope, ScheduledRequest } from "./lib/request-scheduling";

const external = { version: 1, fileName: "reference.wav", sha256: "a".repeat(64), modelSha256: "b".repeat(64), embeddingSpaceId: "clap-lora-v3", preprocessing: "clap-lora-v3-mean-10s-hop5-ffmpeg-v1", durationSeconds: 1, embedding: [1, ...Array(511).fill(0)] };

function setup(beforeSearch?: (params?: Record<string, unknown>) => Promise<void>, results: AudioFileRecord[] = [], externalEnabled = false, configure?: (api: DesktopApi) => void) {
  let serial = 0;
  const snapshots = new Map<string, SearchResponse>();
  const request = vi.fn(async (method: string, params?: Record<string, unknown>) => {
    if (method === "list_workspaces") return { workspaces: [], activeId: null };
    if (method === "search_result_facets") return null;
    if (method === "organization") return { collections: [], tags: [], savedSearches: [], searchHistory: [], recent: [], favoriteLibraries: [] };
    if (method === "jobs") return [];
    if (method === "facets") return { categories: [], history: [] };
    if (method === "health") return { files: 0, vectors: 0, freeBytes: 0 };
    if (method === "preview") return { path: "E:\\synthetic-preview.wav", duration: 1, peaks: [.1, .2], fileId: 7, sourceIdentity: "synthetic" };
    if (method === "start_external_reference") return { id: "reference-job", state: "completed", reference: external };
    if (method !== "search") return {};
    await beforeSearch?.(params);
    if (params?.session_id) {
      const found = snapshots.get(String(params.session_id));
      if (!found) throw new Error("搜索快照已过期");
      return found;
    }
    const response = { sessionId: `session-${++serial}`, results, total: results.length, hasMore: false, warning: null, elapsedMs: 1, totalIsExact: true, withinResults: Boolean(params?.within_session) };
    snapshots.set(response.sessionId, response);
    return response;
  });
  const api = { request, listLibraries: async () => [], inspectSoundSeekerIndex: async () => ({ detected: false, libraries: [] }), toAssetUrl: (path: string) => path, ...(externalEnabled ? { chooseReference: async () => "E:\\reference.wav" } : {}) } as unknown as DesktopApi;
  configure?.(api);
  const view = render(<App api={api} />);
  return { request, snapshots, api, ...view };
}

async function search(query: string) {
  fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
  fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: query } });
  fireEvent.click(screen.getByRole("button", { name: "应用筛选 / 结果内搜索" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "搜索" })).toBeEnabled());
}

describe("snapshot search nodes and batches", () => {
  beforeEach(() => { vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {}); });
  afterEach(() => { cleanup(); localStorage.clear(); vi.restoreAllMocks(); });
  it("does not reactivate an external reference after a pending restoration is edited", async () => {
    let finish: () => void = () => {};
    let delay = false;
    const { request } = setup(async (params) => { if (delay && params?.session_id) await new Promise<void>((resolve) => { finish = resolve; }); }, [], true);
    fireEvent.click(screen.getByText("外部音频找相似"));
    fireEvent.click(screen.getByRole("button", { name: "选择参考音频" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "开始准备参考" })).toBeEnabled());
    fireEvent.click(screen.getByRole("button", { name: "开始准备参考" }));
    fireEvent.click(await screen.findByRole("button", { name: "搜索此参考的相似音效" }));
    await screen.findByRole("button", { name: "切换搜索 参考：reference.wav" });
    delay = true;
    expect(revealHistoryActions(screen.getByRole("group", { name: "搜索操作 参考：reference.wav" }))).toHaveFocus();
    fireEvent.click(historyAction("恢复搜索 参考：reference.wav"));
    await waitFor(() => expect(request.mock.calls.filter(([method]) => method === "search").at(-1)?.[1]?.session_id).toBe("session-1"));
    fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: "wind" } });
    chooseSearchMode("keyword");
    finish();
    await waitFor(() => expect(screen.getByRole("button", { name: "搜索" })).toBeEnabled());
    expect(screen.getByRole("searchbox", { name: "搜索音效" })).toHaveValue("wind");
    expect(screen.queryByText("外部参考：reference.wav")).not.toBeInTheDocument();
    fireEvent.submit(screen.getByRole("form", { name: "搜索控制" }));
    await waitFor(() => expect(request.mock.calls.filter(([method]) => method === "search").at(-1)?.[1]).toMatchObject({ query: "wind", mode: "keyword" }));
    expect(request.mock.calls.filter(([method]) => method === "search").at(-1)?.[1]?.external_reference).toBeUndefined();
  });
  it("activates external audio with the current scope and preserves it when sorting", async () => {
    const { request } = setup(undefined, [], true);
    await search("door");
    fireEvent.click(screen.getByLabelText("在当前全部结果内搜索"));
    fireEvent.click(screen.getByText("外部音频找相似"));
    fireEvent.click(screen.getByRole("button", { name: "选择参考音频" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "开始准备参考" })).toBeEnabled());
    fireEvent.click(screen.getByRole("button", { name: "开始准备参考" }));
    fireEvent.click(await screen.findByRole("button", { name: "搜索此参考的相似音效" }));
    await waitFor(() => expect(request.mock.calls.filter(([method]) => method === "search").at(-1)?.[1]).toMatchObject({ mode: "audio", external_reference: external, within_session: "session-1" }));
    expect(screen.getByRole("button", { name: "切换搜索 参考：reference.wav" })).toBeVisible();
    await waitFor(() => expect(screen.getByRole("button", { name: "搜索" })).toBeEnabled());
    fireEvent.click(screen.getByLabelText("在当前全部结果内搜索"));
    fireEvent.change(screen.getByLabelText("结果排序"), { target: { value: "duration" } });
    fireEvent.click(screen.getByRole("button", { name: "应用筛选 / 结果内搜索" }));
    await waitFor(() => expect(request.mock.calls.filter(([method]) => method === "search").at(-1)?.[1]).toMatchObject({ mode: "audio", external_reference: external, sort: "duration" }));
    expect(request.mock.calls.filter(([method]) => method === "search").at(-1)?.[1]?.reference_id).toBeUndefined();
    await search("new text");
    expect(request.mock.calls.filter(([method]) => method === "search").at(-1)?.[1]?.external_reference).toBeUndefined();
  });
  it("returns to a node and reuses identical searches without rerunning inference", async () => {
    const { request } = setup();
    await search("door");
    await search("wind");
    expect(revealHistoryActions(screen.getByRole("group", { name: "搜索操作 door" }))).toHaveFocus();
    fireEvent.click(historyAction("恢复搜索 door"));
    await waitFor(() => expect(request).toHaveBeenLastCalledWith("search", { session_id: "session-1", limit: 200, offset: 0 }));
    expect(screen.getByRole("searchbox", { name: "搜索音效" })).toHaveValue("door");
    await search("door");
    expect(request.mock.calls.filter(([method, params]) => method === "search" && !params?.session_id)).toHaveLength(2);
    fireEvent.click(historyAction("重新执行当前搜索"));
    await waitFor(() => expect(request.mock.calls.filter(([method, params]) => method === "search" && !params?.session_id)).toHaveLength(3));
  });
  it("does not expand an expired child scope into a root search", async () => {
    const { request, snapshots } = setup();
    await search("door");
    fireEvent.click(screen.getByLabelText("在当前全部结果内搜索"));
    await search("metal");
    snapshots.clear();
    expect(revealHistoryActions(screen.getByRole("group", { name: "搜索操作 metal" }))).toHaveFocus();
    fireEvent.click(historyAction("恢复搜索 metal"));
    expect(await screen.findByRole("alert")).toHaveTextContent("快照已过期");
    expect(request.mock.calls.filter(([method, params]) => method === "search" && !params?.session_id)).toHaveLength(2);
    fireEvent.click(historyAction("重新执行当前搜索"));
    await waitFor(() => expect(request.mock.calls.filter(([method]) => method === "search").at(-1)?.[1]).toMatchObject({ query: "metal", within_session: "session-1" }));
  });
  it("submits the frozen batch preference and parent scope for every line", async () => {
    const { request } = setup();
    await search("door");
    fireEvent.click(screen.getByLabelText("在当前全部结果内搜索"));
    fireEvent.change(screen.getByLabelText("个性化排序"), { target: { value: "boost" } });
    fireEvent.click(screen.getByRole("button", { name: "批量搜索" }));
    fireEvent.change(screen.getByLabelText("批量查询内容"), { target: { value: "metal\nwood" } });
    fireEvent.click(screen.getByRole("button", { name: "执行批量" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "执行批量" })).toBeEnabled());
    const submitted = request.mock.calls.filter(([method, params]) => method === "search" && params?.within_session);
    expect(submitted.map(([, params]) => params?.query)).toEqual(["metal", "wood"]);
    for (const [, params] of submitted) expect(params).toMatchObject({ within_session: "session-1", personalization_mode: "boost" });
    fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
    expect(screen.getByRole("button", { name: "切换搜索 metal" })).toBeVisible();
    expect(screen.getByRole("button", { name: "切换搜索 wood" })).toBeVisible();
  });
  it("keeps the viewed node when an active batch completes and stops unsent lines", async () => {
    let finish: () => void = () => {};
    const { request } = setup(async (params) => {
      if (params?.query === "metal") await new Promise<void>((resolve) => { finish = resolve; });
    });
    await search("door");
    await search("wind");
    fireEvent.click(screen.getByRole("button", { name: "批量搜索" }));
    fireEvent.change(screen.getByLabelText("批量查询内容"), { target: { value: "metal\nwood" } });
    fireEvent.click(screen.getByRole("button", { name: "执行批量" }));
    await waitFor(() => expect(request.mock.calls.filter(([method, params]) => method === "search" && params?.query === "metal")).toHaveLength(1));
    fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
    expect(revealHistoryActions(screen.getByRole("group", { name: "搜索操作 door" }))).toHaveFocus();
    fireEvent.click(historyAction("恢复搜索 door"));
    await waitFor(() => expect(screen.getByRole("searchbox", { name: "搜索音效" })).toHaveValue("door"));
    fireEvent.click(screen.getByRole("button", { name: "批量搜索" }));
    fireEvent.click(screen.getByRole("button", { name: "停止后续查询" }));
    finish();
    await waitFor(() => expect(screen.getByRole("button", { name: "执行批量" })).toBeEnabled());
    expect(screen.getByText("wood · 已停止（结果不保留）")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
    expect(screen.getByRole("searchbox", { name: "搜索音效" })).toHaveValue("door");
    expect(screen.queryByRole("button", { name: "切换搜索 metal" })).not.toBeInTheDocument();
    expect(request.mock.calls.filter(([method, params]) => method === "search" && params?.query === "wood")).toHaveLength(0);
  });
  it("keeps the reference when editing a restored similarity search and leaves it only explicitly", async () => {
    const { request } = setup(undefined, [{ id: 7, libraryId: "library", path: "E:\\synthetic.wav", fileName: "synthetic.wav", extension: "wav", parentPath: "E:\\", sizeBytes: 10, score: 1 }]);
    await search("door");
    fireEvent.click(screen.getByRole("button", { name: "选择 synthetic.wav" }));
    fireEvent.click(screen.getByRole("button", { name: "相似音效" }));
    await waitFor(() => expect(request.mock.calls.filter(([method]) => method === "search").at(-1)?.[1]).toMatchObject({ reference_id: 7, mode: "audio" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "搜索" })).toBeEnabled());
    expect(revealHistoryActions(screen.getByRole("group", { name: "搜索操作 相似：#7" }))).toHaveFocus();
    fireEvent.click(historyAction("恢复搜索 相似：#7"));
    await waitFor(() => expect(request.mock.calls.filter(([method]) => method === "search").at(-1)?.[1]).toHaveProperty("session_id", "session-2"));
    fireEvent.change(screen.getByLabelText("结果排序"), { target: { value: "duration" } });
    fireEvent.click(screen.getByRole("button", { name: "应用筛选 / 结果内搜索" }));
    await waitFor(() => expect(request.mock.calls.filter(([method]) => method === "search").at(-1)?.[1]).toMatchObject({ reference_id: 7, mode: "audio", sort: "duration" }));
    chooseSearchMode("keyword");
    await search("wind");
    expect(request.mock.calls.filter(([method]) => method === "search").at(-1)?.[1]?.reference_id).toBeUndefined();
  });
  it.each(["mode", "text"])("does not reenable an old reference after an in-flight %s edit", async (edit) => {
    let finish: () => void = () => {};
    const { request } = setup(async (params) => {
      if (params?.reference_id) await new Promise<void>((resolve) => { finish = resolve; });
    }, [{ id: 7, libraryId: "library", path: "E:\\synthetic.wav", fileName: "synthetic.wav", extension: "wav", parentPath: "E:\\", sizeBytes: 10, score: 1 }]);
    await search("door");
    fireEvent.click(screen.getByRole("button", { name: "选择 synthetic.wav" }));
    fireEvent.click(screen.getByRole("button", { name: "相似音效" }));
    await waitFor(() => expect(request.mock.calls.filter(([method]) => method === "search").at(-1)?.[1]?.reference_id).toBe(7));
    if (edit === "mode") chooseSearchMode("keyword");
    else fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: "wind" } });
    finish();
    await waitFor(() => expect(screen.getByRole("button", { name: "搜索" })).toBeEnabled());
    expect(screen.queryByText("参考素材 #7")).not.toBeInTheDocument();
    fireEvent.submit(screen.getByRole("form", { name: "搜索控制" }));
    await waitFor(() => expect(request.mock.calls.filter(([method]) => method === "search").at(-1)?.[1]).toMatchObject({ mode: edit === "mode" ? "keyword" : "hybrid", reference_id: undefined }));
  });
});

function deferred<Result>() {
  let resolve!: (value: Result) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<Result>((accept, fail) => { resolve = accept; reject = fail; });
  return { promise, resolve, reject };
}

function scheduledSetup(initialLibrary = false) {
  const operations: { method: string; params: Record<string, unknown>; scope: RequestScope; result: ReturnType<typeof deferred<unknown>>; cancel: ReturnType<typeof vi.fn> }[] = [];
  const view = setup(undefined, [], false, (api) => {
    if (initialLibrary) api.listLibraries = vi.fn().mockResolvedValue([{ id: "library", name: "Fixtures", rootPath: "E:\\fixtures", fileCount: 2 }]);
    api.scheduledRequest = <Result,>(method: string, params: Record<string, unknown>, scope: RequestScope) => {
      const result = deferred<unknown>();
      const cancel = vi.fn().mockResolvedValue({ scope, generation: operations.length + 1, status: "requested" });
      operations.push({ method, params, scope, result, cancel });
      return Object.assign(result.promise, { cancel }) as ScheduledRequest<Result>;
    };
  });
  return { ...view, operations };
}

const file = (id: number): AudioFileRecord => ({ id, libraryId: "library", path: `E:\\fixtures\\sound-${id}.wav`, fileName: `sound-${id}.wav`, extension: "wav", parentPath: "E:\\fixtures", sizeBytes: 10, score: 1 });
const response = (sessionId: string, results: AudioFileRecord[] = [], hasMore = false): SearchResponse => ({ sessionId, results, total: hasMore ? 300 : results.length, hasMore, warning: null, elapsedMs: 1, totalIsExact: true });
const submit = async (query: string) => {
  fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
  fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: query } });
  await act(async () => { fireEvent.submit(screen.getByRole("form", { name: "搜索控制" })); });
};
const startBatch = async () => {
  fireEvent.click(screen.getByRole("button", { name: "批量搜索" }));
  fireEvent.change(screen.getByLabelText("批量查询内容"), { target: { value: "batch-one\nbatch-two" } });
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "执行批量" })); });
};

describe("owned scheduled search operations", () => {
  beforeEach(() => { vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {}); });
  afterEach(() => { cleanup(); localStorage.clear(); vi.restoreAllMocks(); });

  it("allows clicking the actual submit button to replace an in-flight scheduled search", async () => {
    const user = userEvent.setup();
    const { operations } = scheduledSetup();
    const input = screen.getByRole("searchbox", { name: "搜索音效" });
    await user.type(input, "old");
    await user.click(screen.getByRole("button", { name: "搜索" }));
    expect(operations).toHaveLength(1);
    await user.clear(input);
    await user.type(input, "new");
    const submitButton = screen.getByRole("button", { name: "搜索中" });
    expect(submitButton).toBeEnabled();
    await user.click(submitButton);
    expect(operations[0].cancel).toHaveBeenCalledTimes(1);
    expect(operations).toHaveLength(2);
    expect(operations[1]).toMatchObject({ method: "search", scope: "search", params: { query: "new" } });
    await act(async () => operations[1].result.resolve(response("new-session", [file(2)])));
    await act(async () => operations[0].result.resolve(response("old-session", [file(1)])));
    expect(screen.getByRole("button", { name: "选择 sound-2.wav" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "切换搜索 old" })).not.toBeInTheDocument();
  });

  it("keeps the actual submit button disabled during a legacy request", async () => {
    const user = userEvent.setup();
    const pending = deferred<void>();
    const { request } = setup(() => pending.promise);
    const input = screen.getByRole("searchbox", { name: "搜索音效" });
    await user.type(input, "old");
    await user.click(screen.getByRole("button", { name: "搜索" }));
    await user.clear(input);
    await user.type(input, "new");
    const submitButton = screen.getByRole("button", { name: "搜索中" });
    expect(submitButton).toBeDisabled();
    await user.click(submitButton);
    expect(request.mock.calls.filter(([method]) => method === "search")).toHaveLength(1);
    await act(async () => pending.resolve());
    expect(screen.getByRole("button", { name: "搜索" })).toBeEnabled();
  });

  it("keeps the actual submit button disabled during a scan even with scheduled requests", async () => {
    const user = userEvent.setup();
    const pending = deferred<string | null>();
    const { api, operations } = scheduledSetup();
    api.chooseLibrary = () => pending.promise;
    await user.click(screen.getByRole("button", { name: "添加素材库" }));
    const submitButton = screen.getByRole("button", { name: "搜索" });
    expect(submitButton).toBeDisabled();
    await user.click(submitButton);
    expect(operations).toHaveLength(0);
    await act(async () => pending.resolve(null));
    expect(submitButton).toBeEnabled();
  });

  it("does not continue a library chooser from a previous API owner", async () => {
    const user = userEvent.setup();
    const pending = deferred<string | null>();
    const { api, request, operations, rerender } = scheduledSetup();
    api.chooseLibrary = () => pending.promise;
    await user.click(screen.getByRole("button", { name: "添加素材库" }));
    rerender(<App api={{ ...api }} />);
    expect(screen.getByRole("button", { name: "搜索" })).toBeEnabled();
    await submit("current");
    await act(async () => pending.resolve("E:\\old-fixtures"));
    expect(request.mock.calls.filter(([method]) => method === "start_scan")).toHaveLength(0);
    expect(operations[0].cancel).not.toHaveBeenCalled();
    await act(async () => operations[0].result.resolve(response("current")));
  });

  it.each(["scan", "search"])("discards a legacy %s continuation after API replacement", async (phase) => {
    const scan = deferred<{ libraryId: string; libraryName: string; rootPath: string; discoveredFiles: number; indexedFiles: number; failedFiles: number }>();
    const scanResults = deferred<AudioFileRecord[]>();
    const summary = { libraryId: "old", libraryName: "Old fixtures", rootPath: "E:\\old-fixtures", discoveredFiles: 1, indexedFiles: 1, failedFiles: 0 };
    const { api, request, rerender } = setup(undefined, [file(2)], false, (current) => {
      current.request = undefined;
      current.chooseLibrary = vi.fn().mockResolvedValue(summary.rootPath);
      current.scanLibrary = vi.fn().mockImplementation(() => phase === "scan" ? scan.promise : Promise.resolve(summary));
      current.searchAudio = vi.fn().mockReturnValue(scanResults.promise);
    });
    await userEvent.click(screen.getByRole("button", { name: "添加素材库" }));
    await waitFor(() => expect(phase === "scan" ? api.scanLibrary : api.searchAudio).toHaveBeenCalledTimes(1));
    rerender(<App api={{ ...api, request: request as DesktopApi["request"] }} />);
    await search("current");
    await act(async () => { scan.resolve(summary); scanResults.resolve([file(1)]); });
    expect(screen.getByRole("button", { name: "选择 sound-2.wav" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "选择 sound-1.wav" })).not.toBeInTheDocument();
    if (phase === "scan") expect(api.searchAudio).not.toHaveBeenCalled();
  });

  it("rechecks import ownership after waiting for status refresh", async () => {
    const refreshed = deferred<unknown>();
    const { api, operations, request, rerender } = scheduledSetup();
    let imported = false;
    const importingRequest = vi.fn((method: string, params?: Record<string, unknown>) => {
      if (method === "import_index") { imported = true; return Promise.resolve({ files: 1, vectors: 1 }); }
      if (method === "health" && imported) return refreshed.promise;
      return request(method, params);
    });
    api.request = importingRequest as DesktopApi["request"];
    api.inspectSoundSeekerIndex = vi.fn().mockResolvedValue({ detected: true, indexRoot: "E:\\fixtures", libraries: [{ libraryId: "import", displayName: "Import fixture", discoveredCount: 1, importState: "ready" }] });
    rerender(<App api={{ ...api }} />);
    await userEvent.click(screen.getByRole("button", { name: "库与索引" }));
    await userEvent.click(screen.getByRole("button", { name: "导入 SoundSeeker 索引" }));
    await userEvent.click(await screen.findByRole("button", { name: "导入 Import fixture" }));
    await waitFor(() => expect(importingRequest).toHaveBeenLastCalledWith("health"));
    const oldCalls = importingRequest.mock.calls.length;
    rerender(<App api={{ ...api, request: request as DesktopApi["request"] }} />);
    await submit("current");
    await act(async () => refreshed.resolve({ files: 99, vectors: 0, freeBytes: 0 }));
    expect(importingRequest).toHaveBeenCalledTimes(oldCalls);
    expect(operations).toHaveLength(1);
    expect(operations[0].cancel).not.toHaveBeenCalled();
    await act(async () => operations[0].result.resolve(response("current")));
  });

  it("terminalizes only unfinished batch rows on API replacement before any old reply arrives", async () => {
    const { api, operations, rerender } = scheduledSetup();
    await startBatch();
    await act(async () => operations[0].result.resolve(response("completed-batch")));
    expect(operations).toHaveLength(2);
    rerender(<App api={{ ...api }} />);
    expect(screen.getByText("batch-one · 完成")).toBeVisible();
    expect(screen.getByText("batch-two · 已停止（结果不保留）")).toBeVisible();
    await act(async () => operations[1].result.resolve(response("stale-batch")));
    fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
    expect(screen.queryByRole("button", { name: "切换搜索 batch-two" })).not.toBeInTheDocument();
  });

  it("replaces foreground searches and ignores late committed responses", async () => {
    const { operations, request } = scheduledSetup();
    await submit("old");
    expect(operations).toHaveLength(1);
    await submit("new");
    expect(operations[0].cancel).toHaveBeenCalledTimes(1);
    expect(operations.map(({ scope }) => scope)).toEqual(["search", "search"]);
    await act(async () => operations[1].result.resolve(response("new-session", [file(2)])));
    await act(async () => operations[0].result.resolve(response("old-session", [file(1)])));
    expect(screen.getByRole("button", { name: "选择 sound-2.wav" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "切换搜索 old" })).not.toBeInTheDocument();
    expect(operations[1].cancel).not.toHaveBeenCalled();
    expect(request.mock.calls.filter(([method]) => method === "search")).toHaveLength(0);
  });

  it("schedules restore and paging in search scope without allowing late pages to steal a newer view", async () => {
    const { operations } = scheduledSetup();
    await submit("door");
    expect(operations).toHaveLength(1);
    await act(async () => operations[0].result.resolve(response("door-session", [file(1)], true)));
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "下一页" })); });
    expect(operations[1]).toMatchObject({ method: "search", scope: "search", params: { session_id: "door-session", offset: 200, limit: 200 } });
    expect(revealHistoryActions(screen.getByRole("group", { name: "搜索操作 door" }))).toHaveFocus();
    fireEvent.click(historyAction("恢复搜索 door"));
    expect(operations[1].cancel).toHaveBeenCalledTimes(1);
    expect(operations[2]).toMatchObject({ scope: "search", params: { session_id: "door-session", offset: 0, limit: 200 } });
    await submit("new");
    expect(operations[2].cancel).toHaveBeenCalledTimes(1);
    await act(async () => operations[3].result.resolve(response("new-session", [file(3)])));
    await act(async () => { operations[1].result.resolve(response("door-session", [file(2)])); operations[2].result.resolve(response("door-session", [file(1)])); });
    expect(screen.getByRole("searchbox", { name: "搜索音效" })).toHaveValue("new");
    expect(screen.getByRole("button", { name: "选择 sound-3.wav" })).toBeVisible();
    expect(operations[3].cancel).not.toHaveBeenCalled();
  });

  it("cancels only the replaced material preview and cancels its current preview on unmount", async () => {
    const { operations, unmount } = scheduledSetup();
    await submit("door");
    expect(operations).toHaveLength(1);
    await act(async () => operations[0].result.resolve(response("door-session", [file(1), file(2)])));
    fireEvent.click(screen.getByRole("button", { name: "选择 sound-1.wav" }));
    fireEvent.click(screen.getByRole("button", { name: "选择 sound-2.wav" }));
    expect(operations[1]).toMatchObject({ method: "preview", scope: "preview", params: { file_id: 1 } });
    expect(operations[1].cancel).toHaveBeenCalledTimes(1);
    expect(operations[2]).toMatchObject({ method: "preview", scope: "preview", params: { file_id: 2 } });
    expect(operations[0].cancel).not.toHaveBeenCalled();
    await act(async () => operations[1].result.reject(new Error("stale preview failure")));
    expect(screen.queryByText("Error: stale preview failure")).not.toBeInTheDocument();
    unmount();
    expect(operations[2].cancel).toHaveBeenCalledTimes(1);
    await act(async () => operations[2].result.reject({ code: "request_cancelled", message: "gone" }));
  });

  it("stops batch work without cross-cancelling foreground or preview and discards its committed late result", async () => {
    const { operations } = scheduledSetup();
    await submit("door");
    expect(operations).toHaveLength(1);
    await act(async () => operations[0].result.resolve(response("door-session", [file(1)])));
    fireEvent.click(screen.getByRole("button", { name: "选择 sound-1.wav" }));
    await startBatch();
    expect(operations[2]).toMatchObject({ method: "search", scope: "batch", params: { query: "batch-one" } });
    await submit("foreground");
    expect(operations[1].cancel).not.toHaveBeenCalled();
    expect(operations[2].cancel).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "批量搜索" }));
    fireEvent.click(screen.getByRole("button", { name: "停止后续查询" }));
    expect(operations[2].cancel).toHaveBeenCalledTimes(1);
    expect(operations[3].cancel).not.toHaveBeenCalled();
    await act(async () => operations[2].result.resolve(response("batch-session")));
    fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
    expect(screen.queryByRole("button", { name: "切换搜索 batch-one" })).not.toBeInTheDocument();
    expect(operations.filter(({ scope }) => scope === "batch")).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "批量搜索" }));
    expect(screen.getByText("batch-one · 已停止（结果不保留）")).toBeVisible();
    await act(async () => operations[3].result.resolve(response("foreground-session")));
  });

  it("keeps the newer preview when an older cancelled preview returns a committed value", async () => {
    const { operations } = scheduledSetup();
    await submit("door");
    await act(async () => operations[0].result.resolve(response("door-session", [file(1), file(2)])));
    fireEvent.click(screen.getByRole("button", { name: "选择 sound-1.wav" }));
    fireEvent.click(screen.getByRole("button", { name: "选择 sound-2.wav" }));
    await act(async () => operations[2].result.resolve({ path: "E:\\fixtures\\preview-2.wav", duration: 1, peaks: [.1, .2], fileId: 2, sourceIdentity: "second" }));
    await act(async () => operations[1].result.resolve({ path: "E:\\fixtures\\preview-1.wav", duration: 1, peaks: [.1, .2], fileId: 1, sourceIdentity: "first" }));
    expect(screen.getByLabelText("音频预览")).toHaveAttribute("src", "E:\\fixtures\\preview-2.wav");
    expect(operations[2].cancel).not.toHaveBeenCalled();
  });

  it("invalidates pending search, preview and batch on API replacement without cancelling another owner's request", async () => {
    const { operations, api, rerender } = scheduledSetup();
    await submit("door");
    await act(async () => operations[0].result.resolve(response("door-session", [file(1)])));
    fireEvent.click(screen.getByRole("button", { name: "选择 sound-1.wav" }));
    await startBatch();
    await submit("old");
    const [preview, batch, old] = operations.slice(1).filter(({ scope }) => scope !== "thumbnail");
    const owned = operations.slice(1);
    expect([preview.scope, batch.scope, old.scope]).toEqual(["preview", "batch", "search"]);
    const foreign = api.scheduledRequest!("search", {}, "search");
    const foreignRequest = operations.at(-1)!;
    rerender(<App api={{ ...api }} />);
    for (const { cancel } of owned) expect(cancel).toHaveBeenCalledTimes(1);
    expect(foreignRequest.cancel).not.toHaveBeenCalled();
    expect(operations.filter(({ scope }) => scope !== "thumbnail")).toHaveLength(5);
    expect(screen.queryByLabelText("音频预览")).not.toBeInTheDocument();
    await submit("new");
    const next = operations.find(({ method, params }) => method === "search" && params.query === "new")!;
    await act(async () => next.result.resolve(response("new-session", [file(2)])));
    await act(async () => {
      preview.result.reject({ code: "request_cancelled" });
      batch.result.resolve(response("batch-session"));
      old.result.resolve(response("old-session", [file(1)]));
      foreignRequest.result.resolve(response("foreign"));
    });
    await foreign;
    expect(screen.getByRole("button", { name: "选择 sound-2.wav" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "切换搜索 batch-one" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "批量搜索" }));
    expect(screen.getByRole("button", { name: "执行批量" })).toBeEnabled();
    expect(operations.filter(({ scope }) => scope === "batch")).toHaveLength(1);
  });

  it("does not label legacy stop as backend cancellation and guards legacy late foreground responses", async () => {
    const older = deferred<void>();
    setup(async (params) => { if (params?.query === "old") await older.promise; });
    await submit("old");
    await submit("new");
    await waitFor(() => expect(screen.getByRole("button", { name: "搜索" })).toBeEnabled());
    await act(async () => older.resolve());
    expect(screen.queryByRole("button", { name: "切换搜索 old" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "批量搜索" }));
    expect(screen.getByText(/当前接口不支持后端取消/)).toBeVisible();
  });

  it("stops all later batch entries on a structured cancellation without a stop click", async () => {
    const { operations } = scheduledSetup();
    await startBatch();
    expect(operations).toHaveLength(1);
    await act(async () => operations[0].result.reject({ code: "request_cancelled", message: "localized reason" }));
    expect(operations).toHaveLength(1);
    expect(screen.getByText("batch-one · 已停止（结果不保留）")).toBeVisible();
    expect(screen.getByRole("button", { name: "执行批量" })).toBeEnabled();
    fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
    expect(screen.queryByRole("button", { name: "切换搜索 batch-one" })).not.toBeInTheDocument();
  });

  it("unmount cancels only this component's active search and batch and submits nothing later", async () => {
    const { operations, api, unmount } = scheduledSetup();
    const foreign = api.scheduledRequest!("search", {}, "search");
    await startBatch();
    await submit("foreground");
    expect(operations).toHaveLength(3);
    unmount();
    expect(operations[0].cancel).not.toHaveBeenCalled();
    expect(operations[1].cancel).toHaveBeenCalledTimes(1);
    expect(operations[2].cancel).toHaveBeenCalledTimes(1);
    await act(async () => { for (const operation of operations) operation.result.resolve(response("late")); });
    await foreign;
    expect(operations).toHaveLength(3);
  });

  it("schedules initial loading and cancels it when a user search supersedes it", async () => {
    const { operations } = scheduledSetup(true);
    await waitFor(() => expect(operations).toHaveLength(1));
    expect(operations[0]).toMatchObject({ scope: "search", params: { query: "" } });
    await submit("new");
    expect(operations[0].cancel).toHaveBeenCalledTimes(1);
    await act(async () => operations[1].result.resolve(response("new", [file(2)])));
    await act(async () => operations[0].result.resolve(response("initial", [file(1)])));
    expect(screen.getByRole("button", { name: "选择 sound-2.wav" })).toBeVisible();
  });

  it("does not start delayed initial loading after a user search has already reserved ownership", async () => {
    const libraries = deferred<LibraryRecord[]>();
    const { request } = setup(undefined, [], false, (api) => { api.listLibraries = () => libraries.promise; });
    await search("new");
    await act(async () => libraries.resolve([{ id: "library", name: "Fixtures", rootPath: "E:\\fixtures", fileCount: 1, failedCount: 0, status: "ready" }]));
    expect(request.mock.calls.filter(([method]) => method === "search")).toHaveLength(1);
  });

  it("uses error codes rather than text to suppress expected search cancellation", async () => {
    const { operations } = scheduledSetup();
    await submit("cancelled");
    expect(operations).toHaveLength(1);
    await act(async () => operations[0].result.reject({ code: "request_cancelled", message: "localized reason" }));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    await submit("failure");
    await act(async () => operations[1].result.reject(new Error("request_cancelled is just text")));
    expect(screen.getByRole("alert")).toHaveTextContent("request_cancelled is just text");
  });

  it("observes a failing cancel from an optional API implementation without replacing the new result", async () => {
    const logged = vi.spyOn(console, "error").mockImplementation(() => {});
    const { operations } = scheduledSetup();
    await submit("old");
    expect(operations).toHaveLength(1);
    operations[0].cancel.mockRejectedValue(new Error("cancel transport failure"));
    await submit("new");
    await waitFor(() => expect(logged).toHaveBeenCalledWith(expect.stringContaining("cancellation"), expect.objectContaining({ message: "cancel transport failure" })));
    await act(async () => operations[1].result.resolve(response("new")));
    await act(async () => operations[0].result.resolve(response("old")));
    expect(screen.queryByRole("button", { name: "切换搜索 old" })).not.toBeInTheDocument();
  });
});
import { chooseSearchMode } from "./test/search-mode";

import { act, cleanup, fireEvent, screen, waitFor } from "@testing-library/react";
import { renderWithHistory as render } from "./test/render-with-history";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import type { AudioFileRecord, SearchResponse, SoundSeekerIndexStatus } from "./contracts";
import type { DesktopApi } from "./lib/backend";
import { scheduleRequest, type CancellationReceipt, type RequestScope, type RequestScheduling } from "./lib/request-scheduling";

function deferred<Result>() {
  let resolve!: (value: Result) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<Result>((accept, fail) => { resolve = accept; reject = fail; });
  return { promise, resolve, reject };
}

function result(sessionId: string, files: AudioFileRecord[] = []): SearchResponse {
  return { sessionId, results: files, total: files.length, hasMore: false, warning: null, elapsedMs: 1, totalIsExact: true };
}

const fixture: AudioFileRecord = { id: 1, libraryId: "review", path: "E:\\fixtures\\review.wav", fileName: "review.wav", extension: "wav", parentPath: "E:\\fixtures", sizeBytes: 12, score: 1 };

function harness(manualReservation = false) {
  const reservations: { scheduling: RequestScheduling; token: ReturnType<typeof deferred<RequestScheduling>> }[] = [];
  const submissions: { scheduling: RequestScheduling; method: string; params: Record<string, unknown>; response: ReturnType<typeof deferred<unknown>> }[] = [];
  const cancel = vi.fn((scheduling: RequestScheduling): Promise<CancellationReceipt> => Promise.resolve({ ...scheduling, status: "requested" }));
  const invoke = <Result,>(command: string, params: Record<string, unknown>): Promise<Result> => {
    if (command === "reserve_worker_request") {
      const scheduling = { scope: params.scope as RequestScope, generation: reservations.length + 1 };
      const token = deferred<RequestScheduling>();
      reservations.push({ scheduling, token });
      if (!manualReservation) token.resolve(scheduling);
      return token.promise as Promise<Result>;
    }
    if (command === "cancel_worker_request") return cancel(params.scheduling as RequestScheduling) as Promise<Result>;
    if (command !== "worker_request") throw new Error(`Unexpected command ${command}`);
    const response = deferred<unknown>();
    submissions.push({ scheduling: params.scheduling as RequestScheduling, method: String(params.method), params: params.params as Record<string, unknown>, response });
    return response.promise as Promise<Result>;
  };
  const importing = deferred<{ files: number; vectors: number }>();
  const request = vi.fn(async (method: string) => {
    if (method === "list_workspaces") return { workspaces: [], activeId: null };
    if (method === "search_result_facets") return null;
    if (method === "organization") return { collections: [], tags: [], savedSearches: [], searchHistory: [], recent: [], favoriteLibraries: [] };
    if (method === "jobs") return [];
    if (method === "facets") return { categories: [], history: [] };
    if (method === "health") return { files: 0, vectors: 0, freeBytes: 0 };
    if (method === "import_index") return importing.promise;
    return {};
  });
  const api: DesktopApi = {
    request: request as DesktopApi["request"],
    scheduledRequest: <Result,>(method: string, params: Record<string, unknown>, scope: RequestScope) => scheduleRequest<Result>(invoke, method, params, scope),
    chooseLibrary: async () => null,
    inspectSoundSeekerIndex: vi.fn().mockResolvedValue({ detected: false, libraries: [] }),
    listLibraries: async () => [],
    scanLibrary: vi.fn(),
    searchAudio: async () => [],
    toAssetUrl: (path) => path,
  };
  return { api, reservations, submissions, cancel, invoke, importing, request };
}

async function submit(query: string) {
  await userEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
  fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: query } });
  await userEvent.click(screen.getByRole("button", { name: /^搜索$/ }));
}

async function startBatch() {
  await userEvent.click(screen.getByRole("button", { name: "批量搜索" }));
  fireEvent.change(screen.getByLabelText("批量查询内容"), { target: { value: "review-first\nreview-second" } });
  await userEvent.click(screen.getByRole("button", { name: "执行批量" }));
}

async function startImport(current: ReturnType<typeof harness>) {
  const status: SoundSeekerIndexStatus = {
    detected: true, indexRoot: "E:\\fixtures", libraryCount: 1, discoveredCount: 1, browsableCount: 1, searchableCount: 1, readyForImport: true,
    libraries: [{ libraryId: "review", displayName: "Review fixture", sourcePath: "E:\\fixtures", discoveredCount: 1, browsableCount: 1, searchableCount: 1, failures: 0,
      embeddingSpaceId: "clap-lora-v3", encoderVersion: "review", vectorsComplete: true, vectorArtifactsValid: true, importState: "ready", statusMessage: "ready" }],
  };
  vi.mocked(current.api.inspectSoundSeekerIndex).mockResolvedValue(status);
  const view = render(<App api={current.api} />);
  await userEvent.click(screen.getByRole("button", { name: "库与索引" }));
  await userEvent.click(screen.getByRole("button", { name: "导入 SoundSeeker 索引" }));
  await userEvent.click(await screen.findByRole("button", { name: "导入 Review fixture" }));
  expect(current.request).toHaveBeenCalledWith("import_index", expect.anything());
  return view;
}

describe("independent cancellation contract review", () => {
  beforeEach(() => { vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {}); });
  afterEach(() => { cleanup(); localStorage.clear(); vi.restoreAllMocks(); });

  it("unmount during three owned reservations records out-of-order tokens without submitting any work", async () => {
    const current = harness(true);
    const view = render(<App api={current.api} />);
    await submit("initial");
    await act(async () => current.reservations[0].token.resolve(current.reservations[0].scheduling));
    await act(async () => current.submissions[0].response.resolve(result("initial", [fixture])));
    await userEvent.click(screen.getByRole("button", { name: "选择 review.wav" }));
    await startBatch();
    await submit("foreground");
    const foreground = current.reservations.filter(({ scheduling }) => scheduling.scope !== "thumbnail");
    const artwork = current.reservations.filter(({ scheduling }) => scheduling.scope === "thumbnail");
    expect(foreground.map(({ scheduling }) => scheduling.scope)).toEqual(["search", "preview", "batch", "search"]);
    view.unmount();
    expect(current.cancel).not.toHaveBeenCalled();
    const pending = [foreground[3], foreground[1], foreground[2], ...artwork];
    for (const { token, scheduling } of pending) {
      await act(async () => token.resolve(scheduling));
    }
    expect(current.submissions).toHaveLength(1);
    expect(current.cancel.mock.calls.map(([scheduling]) => scheduling)).toEqual(pending.map(({ scheduling }) => scheduling));
  });

  it("an old API reservation arriving last cannot submit work or cancel the new API's search", async () => {
    const previous = harness(true);
    const current = harness();
    const view = render(<App api={previous.api} />);
    await submit("previous");
    view.rerender(<App api={current.api} />);
    await submit("current");
    await act(async () => current.submissions[0].response.resolve(result("current")));
    await act(async () => previous.reservations[0].token.resolve(previous.reservations[0].scheduling));
    expect(previous.submissions).toHaveLength(0);
    expect(previous.cancel).toHaveBeenCalledExactlyOnceWith(previous.reservations[0].scheduling);
    expect(current.cancel).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "切换搜索 current" })).toBeVisible();
  });

  it("out-of-order reservations and committed completions cannot overwrite the new view", async () => {
    const current = harness(true);
    render(<App api={current.api} />);
    await submit("previous");
    await userEvent.click(screen.getByRole("button", { name: "全部资源" }));
    expect(current.reservations).toHaveLength(2);
    await act(async () => current.reservations[1].token.resolve(current.reservations[1].scheduling));
    await act(async () => current.submissions[0].response.resolve(result("current", [fixture])));
    await act(async () => current.reservations[0].token.resolve(current.reservations[0].scheduling));
    expect(current.submissions).toHaveLength(1);
    expect(current.cancel).toHaveBeenCalledExactlyOnceWith(current.reservations[0].scheduling);
    expect(screen.getByRole("button", { name: "选择 review.wav" })).toBeVisible();
  });

  it("failed batch cancel remains observed and a committed late result adds no nodes or entries", async () => {
    const logged = vi.spyOn(console, "error").mockImplementation(() => {});
    const current = harness();
    current.cancel.mockRejectedValue({ code: "transport", message: "review cancel failed" });
    render(<App api={current.api} />);
    await startBatch();
    await userEvent.click(screen.getByRole("button", { name: "停止后续查询" }));
    await waitFor(() => expect(logged).toHaveBeenCalled());
    await act(async () => current.submissions[0].response.resolve(result("committed")));
    expect(current.submissions).toHaveLength(1);
    expect(screen.getByText("review-first · 已停止（结果不保留）")).toBeVisible();
    expect(screen.getByText("review-second · 已停止（结果不保留）")).toBeVisible();
    expect(screen.getByRole("button", { name: "执行批量" })).toBeEnabled();
    await userEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
    expect(screen.queryByRole("button", { name: "切换搜索 review-first" })).not.toBeInTheDocument();
  });

  it("API replacement gives stopped batch rows terminal status rather than leaving running and pending forever", async () => {
    const previous = harness();
    const current = harness();
    const view = render(<App api={previous.api} />);
    await startBatch();
    view.rerender(<App api={current.api} />);
    await act(async () => previous.submissions[0].response.reject({ code: "request_cancelled" }));
    expect(previous.cancel).toHaveBeenCalledExactlyOnceWith(previous.submissions[0].scheduling);
    expect(previous.submissions).toHaveLength(1);
    expect(screen.getByRole("button", { name: "执行批量" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "停止后续查询" })).toBeDisabled();
    expect.soft(screen.queryByText("review-first · 执行中")).not.toBeInTheDocument();
    expect.soft(screen.queryByText("review-second · 等待")).not.toBeInTheDocument();
  });

  it("a pending import completing after unmount does not create a new unowned scheduled search", async () => {
    const current = harness();
    const view = await startImport(current);
    view.unmount();
    await act(async () => current.importing.resolve({ files: 1, vectors: 1 }));
    expect.soft(current.reservations).toHaveLength(0);
    expect.soft(current.submissions).toHaveLength(0);
  });

  it("a previous API's import completion cannot cancel the current API's owned search", async () => {
    const previous = harness();
    const current = harness();
    const view = await startImport(previous);
    view.rerender(<App api={current.api} />);
    await submit("current");
    expect(current.submissions).toHaveLength(1);
    await act(async () => previous.importing.resolve({ files: 1, vectors: 1 }));
    expect.soft(previous.reservations).toHaveLength(0);
    expect.soft(current.cancel).not.toHaveBeenCalled();
    const currentFile = { ...fixture, id: 2, fileName: "current.wav", path: "E:\\fixtures\\current.wav" };
    await act(async () => current.submissions[0].response.resolve(result("current", [currentFile])));
    await act(async () => previous.submissions[0]?.response.resolve(result("stale-import", [fixture])));
    expect(screen.queryByRole("button", { name: "选择 current.wav" })).toBeInTheDocument();
  });
});

import { revealHistoryActions } from "./test/history-actions";
import { act, cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { renderWithHistory as render } from "./test/render-with-history";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import type { AudioFileRecord, ExternalReference, RetrievalPolicy, SearchResponse } from "./contracts";
import type { DesktopApi } from "./lib/backend";
import type { RequestScope, ScheduledRequest } from "./lib/request-scheduling";
import { emptyOrganization } from "./organization-model";

const auto = { version: 1, mode: "auto" } as const;
const manual = (threshold: number): RetrievalPolicy => ({ version: 1, mode: "manual", threshold });
const sound: AudioFileRecord = { id: 7, libraryId: "review", path: "E:\\review-sound.wav", fileName: "review-sound.wav", extension: "wav", parentPath: "E:\\", sizeBytes: 20, score: .02 };
const reference: ExternalReference = {
  version: 1, fileName: "review-reference.wav", sha256: "a".repeat(64), modelSha256: "b".repeat(64),
  embeddingSpaceId: "clap-lora-v3", preprocessing: "clap-lora-v3-mean-10s-hop5-ffmpeg-v1",
  durationSeconds: 1, embedding: [1, ...Array(511).fill(0)],
};

function deferred<Result>() {
  let resolve!: (value: Result) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<Result>((accept, fail) => { resolve = accept; reject = fail; });
  return { promise, resolve, reject };
}

interface Operation {
  method: string;
  params: Record<string, unknown>;
  scope: RequestScope;
  completion: ReturnType<typeof deferred<unknown>>;
  cancel: ReturnType<typeof vi.fn>;
}

function makeApi() {
  const operations: Operation[] = [];
  const chooser = vi.fn<() => Promise<string | null>>().mockResolvedValue("E:\\review-reference.wav");
  const request = vi.fn(async (method: string, params: Record<string, unknown> = {}) => {
    if (method === "list_workspaces") return { workspaces: [], activeId: null };
    if (method === "search_result_facets") return null;
    if (method === "organization") return emptyOrganization;
    if (method === "jobs") return [];
    if (method === "facets") return { categories: [], history: [] };
    if (method === "health") return { files: 0, vectors: 0, freeBytes: 0 };
    if (method === "start_external_reference") return { id: "review-job", state: "completed", reference };
    return params;
  });
  const api = {
    request,
    chooseReference: chooser,
    listLibraries: async () => [],
    inspectSoundSeekerIndex: async () => ({ detected: false, libraries: [] }),
    toAssetUrl: (path: string) => path,
    scheduledRequest<Result>(method: string, params: Record<string, unknown>, scope: RequestScope) {
      const completion = deferred<unknown>();
      const cancel = vi.fn().mockResolvedValue({ scope, generation: operations.length + 1, status: "requested" });
      operations.push({ method, params: structuredClone(params), scope, completion, cancel });
      if (method === "preview") completion.resolve({ path: "E:\\review-preview.wav", duration: 1, peaks: [.1], fileId: 7, sourceIdentity: "review" });
      return Object.assign(completion.promise, { cancel }) as ScheduledRequest<Result>;
    },
  } as unknown as DesktopApi;
  return { api, request, chooser, operations, searches: () => operations.filter((operation) => operation.method === "search") };
}

function reply(sessionId: string, policy?: RetrievalPolicy, overrides: Partial<SearchResponse> = {}): SearchResponse {
  const threshold = policy?.mode === "manual" ? policy.threshold : policy?.mode === "auto" ? .61 : null;
  return {
    sessionId, results: [sound], total: 1, hasMore: false, warning: null, elapsedMs: 1, totalIsExact: true,
    retrieval: {
      version: 1, algorithm: "clap-tail-v1", scoreDomain: "clap_similarity",
      requestedMode: policy?.mode ?? "all", applied: threshold !== null,
      reason: policy?.mode === "manual" ? "manual_threshold" : policy?.mode === "auto" ? "auto_distribution" : "all_candidates",
      threshold, candidateCount: 10, semanticCandidateCount: 10, semanticAcceptedCount: 1,
      keywordCandidateCount: 0, acceptedCount: 1, excludedCount: 9, keywordRetainedBelowThreshold: 0,
    },
    ...overrides,
  };
}

async function complete(operation: Operation, sessionId: string, policy?: RetrievalPolicy, overrides: Partial<SearchResponse> = {}) {
  await act(async () => { operation.completion.resolve(reply(sessionId, policy, overrides)); });
}

function editPolicy(mode: "all" | "auto" | "manual", threshold?: string) {
  fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
  fireEvent.change(screen.getByLabelText("检索策略"), { target: { value: mode } });
  if (threshold !== undefined) fireEvent.change(screen.getByLabelText("CLAP 相似度下限"), { target: { value: threshold } });
}

async function submit(query: string) {
  fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
  fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: query } });
  await act(async () => { fireEvent.submit(screen.getByRole("form", { name: "搜索控制" })); });
}

async function startBatch(value: string) {
  fireEvent.click(screen.getByRole("button", { name: "批量搜索" }));
  fireEvent.change(screen.getByLabelText("批量查询内容"), { target: { value } });
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "执行批量" })); });
}

async function saveExecuted(harness: ReturnType<typeof makeApi>) {
  fireEvent.click(screen.getByRole("button", { name: "素材管理" }));
  fireEvent.change(screen.getByLabelText("保存搜索名称"), { target: { value: "review executed" } });
  fireEvent.click(screen.getByRole("button", { name: "保存本次搜索" }));
  await waitFor(() => expect(harness.request.mock.calls.some(([method]) => method === "save_search")).toBe(true));
  return harness.request.mock.calls.filter(([method]) => method === "save_search").at(-1)?.[1]?.options;
}

describe("independent retrieval integration ownership review", () => {
  beforeEach(() => { vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {}); });
  afterEach(() => { cleanup(); localStorage.clear(); vi.restoreAllMocks(); });

  it("a late restored snapshot cannot replace a newer executed policy, diagnostics or saved conditions", async () => {
    const harness = makeApi();
    render(<App api={harness.api} />);
    editPolicy("manual", ".2");
    await submit("old manual");
    await complete(harness.searches()[0], "old-snapshot", manual(.2));
    editPolicy("auto");
    await submit("middle auto");
    await complete(harness.searches()[1], "middle-snapshot", auto);
    expect(revealHistoryActions(screen.getByRole("group", { name: "搜索操作 old manual" }))).toHaveFocus();
    fireEvent.click(screen.getByRole("button", { name: "恢复搜索 old manual" }));
    const restoring = harness.searches()[2];
    expect(restoring.params).toEqual({ session_id: "old-snapshot", offset: 0, limit: 200 });
    editPolicy("manual", ".8");
    await submit("fresh manual");
    expect(restoring.cancel).toHaveBeenCalledTimes(1);
    await complete(harness.searches()[3], "fresh-snapshot", manual(.8));
    await complete(restoring, "old-snapshot", manual(.2));
    expect(screen.getByRole("searchbox", { name: "搜索音效" })).toHaveValue("fresh manual");
    expect(screen.getByLabelText("CLAP 相似度下限")).toHaveValue(.8);
    fireEvent.click(screen.getByRole("button", { name: "库与索引" }));
    expect(screen.getByRole("status", { name: "检索筛选结果" })).toHaveTextContent("0.8000");
    expect(await saveExecuted(harness)).toMatchObject({ query: "fresh manual", retrievalPolicy: manual(.8) });
  });

  it("paging ignores an invalid unsent policy and retains the executed policy after a failed replacement", async () => {
    const harness = makeApi();
    render(<App api={harness.api} />);
    editPolicy("manual", ".2");
    await submit("committed manual");
    await complete(harness.searches()[0], "committed-snapshot", manual(.2), { total: 201, hasMore: true });
    editPolicy("manual", "");
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "下一页" })); });
    expect(harness.searches()[1].params).toEqual({ session_id: "committed-snapshot", limit: 200, offset: 200 });
    await complete(harness.searches()[1], "committed-snapshot", manual(.2), { total: 201 });
    expect(screen.getByLabelText("CLAP 相似度下限")).toHaveValue(null);
    editPolicy("auto");
    await submit("failed auto");
    await act(async () => { harness.searches()[2].completion.reject(new Error("review injected search failure")); });
    expect(screen.getByLabelText("检索策略")).toHaveValue("auto");
    fireEvent.click(screen.getByRole("button", { name: "库与索引" }));
    expect(screen.getByRole("status", { name: "检索筛选结果" })).toHaveTextContent("0.2000");
    expect(await saveExecuted(harness)).toMatchObject({ query: "committed manual", retrievalPolicy: manual(.2) });
  });

  it("batch children retain their frozen gate and parent while later foreground work owns the visible result", async () => {
    const harness = makeApi();
    render(<App api={harness.api} />);
    await submit("root");
    await complete(harness.searches()[0], "root-snapshot");
    fireEvent.click(screen.getByLabelText("在当前全部结果内搜索"));
    editPolicy("manual", ".3");
    await startBatch("batch-one\nbatch-two");
    const firstBatch = harness.searches()[1];
    expect(firstBatch.params).toMatchObject({ query: "batch-one", within_session: "root-snapshot", retrieval_policy: manual(.3) });
    fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
    fireEvent.click(screen.getByLabelText("在当前全部结果内搜索"));
    editPolicy("auto");
    await submit("foreground auto");
    await complete(harness.searches()[2], "foreground-snapshot", auto);
    await complete(firstBatch, "batch-one-snapshot", manual(.3), { withinResults: true, scopeTotal: 1 });
    const secondBatch = harness.searches()[3];
    expect(secondBatch.scope).toBe("batch");
    expect(secondBatch.params).toMatchObject({ query: "batch-two", within_session: "root-snapshot", retrieval_policy: manual(.3) });
    await complete(secondBatch, "batch-two-snapshot", manual(.3), { withinResults: true, scopeTotal: 1 });
    expect(screen.getByRole("searchbox", { name: "搜索音效" })).toHaveValue("foreground auto");
    fireEvent.click(screen.getByRole("button", { name: "库与索引" }));
    expect(screen.getByRole("status", { name: "检索筛选结果" })).toHaveTextContent("0.6100");
    fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
    expect(revealHistoryActions(screen.getByRole("group", { name: "搜索操作 batch-one" }))).toHaveFocus();
    fireEvent.click(screen.getByRole("button", { name: "恢复搜索 batch-one" }));
    expect(harness.searches()[4].params).toEqual({ session_id: "batch-one-snapshot", offset: 0, limit: 200 });
    await complete(harness.searches()[4], "batch-one-snapshot", manual(.3), { withinResults: true, scopeTotal: 1 });
    expect(screen.getByLabelText("CLAP 相似度下限")).toHaveValue(.3);
    expect(screen.getByLabelText("在当前全部结果内搜索")).toBeChecked();
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "重新执行当前搜索" })); });
    expect(harness.searches()[5].params).toMatchObject({ query: "batch-one", retrieval_policy: manual(.3), within_session: "root-snapshot" });
  });

  it("replacing the API invalidates old restore and batch policy completions", async () => {
    const old = makeApi();
    const view = render(<App api={old.api} />);
    editPolicy("manual", ".3");
    await submit("old result");
    await complete(old.searches()[0], "old-snapshot", manual(.3));
    await startBatch("old batch\nunsent batch");
    const batch = old.searches()[1];
    fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
    expect(revealHistoryActions(screen.getByRole("group", { name: "搜索操作 old result" }))).toHaveFocus();
    fireEvent.click(screen.getByRole("button", { name: "恢复搜索 old result" }));
    const restore = old.searches()[2];
    const current = makeApi();
    view.rerender(<App api={current.api} />);
    expect(batch.cancel).toHaveBeenCalledTimes(1);
    expect(restore.cancel).toHaveBeenCalledTimes(1);
    editPolicy("auto");
    await submit("current result");
    await complete(current.searches()[0], "current-snapshot", auto);
    await complete(batch, "old-batch-snapshot", manual(.3));
    await complete(restore, "old-snapshot", manual(.3));
    expect(old.searches()).toHaveLength(3);
    expect(current.searches()[0].cancel).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "切换搜索 old batch" })).not.toBeInTheDocument();
    expect(screen.getByRole("searchbox", { name: "搜索音效" })).toHaveValue("current result");
    expect(screen.getByLabelText("检索策略")).toHaveValue("auto");
    fireEvent.click(screen.getByRole("button", { name: "库与索引" }));
    expect(screen.getByRole("status", { name: "检索筛选结果" })).toHaveTextContent("0.6100");
  });

  it("external preparation waits for activation and then uses the current gate and full parent token", async () => {
    const harness = makeApi();
    const choice = deferred<string | null>();
    harness.chooser.mockReturnValueOnce(choice.promise);
    render(<App api={harness.api} />);
    editPolicy("manual", ".2");
    await submit("root");
    await complete(harness.searches()[0], "root-snapshot", manual(.2));
    fireEvent.click(screen.getByText("外部音频找相似"));
    fireEvent.click(screen.getByRole("button", { name: "选择参考音频" }));
    editPolicy("auto");
    await submit("new parent");
    await complete(harness.searches()[1], "new-parent-snapshot", auto);
    fireEvent.click(screen.getByLabelText("在当前全部结果内搜索"));
    await act(async () => { choice.resolve("E:\\review-reference.wav"); });
    fireEvent.click(screen.getByRole("button", { name: "开始准备参考" }));
    const activate = await screen.findByRole("button", { name: "搜索此参考的相似音效" });
    expect(harness.searches()).toHaveLength(2);
    await act(async () => { fireEvent.click(activate); });
    expect(harness.searches()[2].params).toMatchObject({ mode: "audio", query: "", external_reference: reference, within_session: "new-parent-snapshot", retrieval_policy: auto });
    expect(harness.searches()[2].params.reference_id).toBeUndefined();
    await complete(harness.searches()[2], "external-snapshot", auto, { withinResults: true, scopeTotal: 1 });
    editPolicy("manual", ".4");
    fireEvent.click(within(screen.getByRole("group", { name: "结果栏 参考 · review-reference.wav" })).getByRole("button", { name: "选择 review-sound.wav" }));
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "相似音效" })); });
    expect(harness.searches()[3].params).toMatchObject({ mode: "audio", reference_id: 7, retrieval_policy: manual(.4), within_session: "external-snapshot" });
    expect(harness.searches()[3].params).not.toHaveProperty("external_reference");
  });

  it("legacy snapshots never inherit previous gate diagnostics or persisted policy", async () => {
    const harness = makeApi();
    render(<App api={harness.api} />);
    editPolicy("auto");
    await submit("auto root");
    await complete(harness.searches()[0], "auto-snapshot", auto);
    editPolicy("all");
    await submit("legacy root");
    await complete(harness.searches()[1], "legacy-snapshot", undefined, { retrieval: undefined });
    fireEvent.click(screen.getByRole("button", { name: "库与索引" }));
    expect(screen.getByRole("status", { name: "检索筛选结果" })).toHaveTextContent("未提供筛选统计");
    expect(screen.getByRole("status", { name: "检索筛选结果" })).not.toHaveTextContent("0.6100");
    expect(await saveExecuted(harness)).not.toHaveProperty("retrievalPolicy");
  });

  it("a pending reference chooser must not dispatch to the previous API after ownership changes", async () => {
    const old = makeApi();
    const choice = deferred<string | null>();
    old.chooser.mockReturnValueOnce(choice.promise);
    const view = render(<App api={old.api} />);
    fireEvent.click(screen.getByText("外部音频找相似"));
    fireEvent.click(screen.getByRole("button", { name: "选择参考音频" }));
    expect(old.chooser).toHaveBeenCalledTimes(1);
    const current = makeApi();
    view.rerender(<App api={current.api} />);
    editPolicy("auto");
    await act(async () => { choice.resolve("E:\\old-owner-reference.wav"); });
    expect(old.request.mock.calls.filter(([method]) => method === "start_external_reference")).toHaveLength(0);
    expect(current.request.mock.calls.filter(([method]) => method === "start_external_reference")).toHaveLength(0);
    expect(screen.queryByRole("button", { name: "搜索此参考的相似音效" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "外部音频找相似" }));
    expect(screen.getByRole("button", { name: "选择参考音频" })).toBeEnabled();
  });
});

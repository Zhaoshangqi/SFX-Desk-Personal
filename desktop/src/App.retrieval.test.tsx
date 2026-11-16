import { revealHistoryActions } from "./test/history-actions";
import { act, cleanup, fireEvent, screen, waitFor } from "@testing-library/react";
import { renderWithHistory as render } from "./test/render-with-history";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import type { DesktopApi } from "./lib/backend";
import type { AudioFileRecord, SearchResponse } from "./contracts";
import { emptyOrganization, type OrganizationSummary } from "./organization-model";

const auto = { version: 1, mode: "auto" } as const;
const manual = { version: 1, mode: "manual", threshold: .3 } as const;
const external = { version: 1, fileName: "reference.wav", sha256: "a".repeat(64), modelSha256: "b".repeat(64), embeddingSpaceId: "clap-lora-v3", preprocessing: "clap-lora-v3-mean-10s-hop5-ffmpeg-v1", durationSeconds: 1, embedding: [1, ...Array(511).fill(0)] };
const file: AudioFileRecord = { id: 7, libraryId: "library", path: "E:\\synthetic.wav", fileName: "synthetic.wav", extension: "wav", parentPath: "E:\\", sizeBytes: 10, score: .03 };
const diagnostics = { version: 1, algorithm: "clap-tail-v1", scoreDomain: "clap_similarity", requestedMode: "auto", applied: true, reason: "auto_distribution", threshold: .4, candidateCount: 10, semanticCandidateCount: 9, semanticAcceptedCount: 2, keywordCandidateCount: 2, acceptedCount: 3, excludedCount: 7, keywordRetainedBelowThreshold: 1 };

function setup(settings: { before?: (params: Record<string, unknown>) => Promise<void>; response?: Record<string, unknown>; organization?: OrganizationSummary } = {}) {
  let serial = 0;
  const snapshots = new Map<string, SearchResponse>();
  const request = vi.fn(async (method: string, params: Record<string, unknown> = {}) => {
    if (method === "list_workspaces") return { workspaces: [], activeId: null };
    if (method === "search_result_facets") return null;
    if (method === "organization") return settings.organization ?? emptyOrganization;
    if (method === "jobs") return [];
    if (method === "facets") return { categories: [], history: [] };
    if (method === "health") return { files: 0, vectors: 0, freeBytes: 0 };
    if (method === "preview") return { path: "E:\\synthetic-preview.wav", duration: 1, peaks: [.1, .2], fileId: 7, sourceIdentity: "synthetic" };
    if (method === "start_external_reference") return { id: "reference-job", state: "completed", reference: external };
    if (method !== "search") return {};
    await settings.before?.(params);
    if (params.session_id) {
      const found = snapshots.get(String(params.session_id));
      if (!found) throw new Error("搜索快照已过期");
      return found;
    }
    const response = { sessionId: `session-${++serial}`, results: [file], total: 1, hasMore: false, warning: null, elapsedMs: 1, totalIsExact: true, withinResults: Boolean(params.within_session), ...settings.response } as SearchResponse;
    snapshots.set(response.sessionId!, response);
    return response;
  });
  const api = { request, listLibraries: async () => [], inspectSoundSeekerIndex: async () => ({ detected: false, libraries: [] }), toAssetUrl: (path: string) => path, chooseReference: async () => "E:\\reference.wav" } as unknown as DesktopApi;
  const view = render(<App api={api} />);
  const searches = () => request.mock.calls.filter(([method]) => method === "search").map(([, params]) => params!);
  return { ...view, request, searches, snapshots };
}

function policy(mode: string, threshold?: string) {
  fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
  fireEvent.change(screen.getByLabelText("检索策略"), { target: { value: mode } });
  if (threshold !== undefined) fireEvent.change(screen.getByLabelText("CLAP 相似度下限"), { target: { value: threshold } });
}
async function search(query: string) {
  fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
  fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: query } });
  fireEvent.click(screen.getByRole("button", { name: "应用筛选 / 结果内搜索" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "搜索" })).toBeEnabled());
}
async function chooseExternal() {
  fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
  fireEvent.click(screen.getByText("外部音频找相似"));
  fireEvent.click(screen.getByRole("button", { name: "选择参考音频" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "开始准备参考" })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: "开始准备参考" }));
  fireEvent.click(await screen.findByRole("button", { name: "搜索此参考的相似音效" }));
}

describe("retrieval policy workflow", () => {
  beforeEach(() => { vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {}); });
  afterEach(() => { cleanup(); localStorage.clear(); vi.restoreAllMocks(); });
  it("shows refinement grammar only for a keyword parent-scope draft", async () => {
    setup();
    expect(screen.queryByRole("note", { name: "结果内关键词语法" })).not.toBeInTheDocument();
    await search("door");
    fireEvent.click(screen.getByLabelText("在当前全部结果内搜索"));
    fireEvent.click(screen.getByRole("button", { name: /^关键词$/ }));
    expect(screen.getByRole("note", { name: "结果内关键词语法" })).toHaveTextContent("or");
    expect(screen.getByRole("note", { name: "结果内关键词语法" })).toHaveTextContent("-wood");
    fireEvent.click(screen.getByLabelText("在当前全部结果内搜索"));
    expect(screen.queryByRole("note", { name: "结果内关键词语法" })).not.toBeInTheDocument();
  });
  it("renders inherited-score provenance while keeping missing legacy gate diagnostics unknown", async () => {
    setup({ response: { withinResults: true, scopeTotal: 500, refinement: {
      version: 1, policy: "keyword-refinement-v1", projectionPolicy: "soundseeker-fields-native-fallback-v1",
      orderPolicy: "parent", eligibleCount: 400, matchedCount: 1,
      scoreOrigin: { mode: "semantic", query: "metal door", translatedQuery: null, personalizationMode: "neutral" },
    } } });
    await search("metal");
    const status = screen.getByRole("status", { name: "关键词细化结果" });
    expect(status).toHaveTextContent("不重新计算相关度");
    expect(status).toHaveTextContent("继承的历史检索筛选（非本次应用）：未知");
    expect(status).toHaveTextContent("不能判断是否应用筛选");
    expect(status).not.toHaveTextContent("原执行：未筛选");
    expect(screen.queryByRole("status", { name: "检索筛选结果" })).not.toBeInTheDocument();
  });
  it("disables the retained demote draft during keyword refinement while showing the parent's historical boost and gate", async () => {
    const retrieval = { ...diagnostics, requestedMode: "manual", reason: "manual_threshold", threshold: .3 };
    const response: Record<string, unknown> = { retrieval, personalizationMode: "boost", personalizationPolicy: "usage-prior-v1" };
    const { searches } = setup({ response });
    fireEvent.click(screen.getByRole("button", { name: /^CLAP 语义$/ }));
    fireEvent.change(screen.getByLabelText("个性化排序"), { target: { value: "boost" } });
    policy("manual", ".3");
    await search("metal door");
    expect(searches().at(-1)).toMatchObject({ mode: "semantic", personalization_mode: "boost", retrieval_policy: manual });
    fireEvent.change(screen.getByLabelText("个性化排序"), { target: { value: "demote" } });
    policy("manual", ".9");
    fireEvent.click(screen.getByLabelText("在当前全部结果内搜索"));
    fireEvent.click(screen.getByRole("button", { name: /^关键词$/ }));
    expect(screen.getByLabelText("个性化排序")).toBeDisabled();
    expect(screen.getByLabelText("个性化排序")).toHaveValue("demote");
    expect(screen.getByLabelText("个性化排序")).toHaveAttribute("title", expect.stringContaining("草稿保留"));
    response.refinement = {
      version: 1, policy: "keyword-refinement-v1", projectionPolicy: "soundseeker-fields-native-fallback-v1",
      orderPolicy: "parent", eligibleCount: 1, matchedCount: 1,
      scoreOrigin: { mode: "semantic", query: "metal door", translatedQuery: null, retrieval, personalizationMode: "boost", personalizationPolicy: "usage-prior-v1" },
    };
    delete response.retrieval;
    delete response.personalizationMode;
    delete response.personalizationPolicy;
    await search("metal");
    expect(searches().at(-1)).toMatchObject({ mode: "keyword", within_session: "session-1" });
    const status = screen.getByRole("status", { name: "关键词细化结果" });
    expect(status).toHaveTextContent("继承的历史检索筛选（非本次应用）");
    expect(status).toHaveTextContent("原请求：指定相似度");
    expect(status).toHaveTextContent("原执行：已筛选");
    expect(status).toHaveTextContent("CLAP ≥ 0.3");
    expect(status).not.toHaveTextContent("0.9");
    expect(status).toHaveTextContent("模式：常用浮上（boost）");
    expect(status).toHaveTextContent("策略：usage-prior-v1");
    expect(status).not.toHaveTextContent("冷门浮上（demote）");
    expect(screen.getByLabelText("个性化排序")).toBeDisabled();
    expect(screen.getByLabelText("个性化排序")).toHaveValue("demote");
    fireEvent.click(screen.getByRole("button", { name: /^混合$/ }));
    expect(screen.getByLabelText("个性化排序")).toBeEnabled();
    expect(screen.getByLabelText("个性化排序")).toHaveValue("demote");
    delete response.refinement;
    await search("wind");
    expect(searches().at(-1)).toMatchObject({ mode: "hybrid", personalization_mode: "demote", within_session: "session-2" });
    fireEvent.click(screen.getByRole("button", { name: /^关键词$/ }));
    expect(screen.getByLabelText("个性化排序")).toBeDisabled();
    fireEvent.click(screen.getByLabelText("在当前全部结果内搜索"));
    expect(screen.getByLabelText("个性化排序")).toBeEnabled();
    expect(screen.getByLabelText("个性化排序")).toHaveValue("demote");
    await search("root words");
    expect(searches().at(-1)).toMatchObject({ mode: "keyword", personalization_mode: "demote" });
    expect(searches().at(-1)).not.toHaveProperty("within_session");
  });
  it.each(["internal", "external"])("keeps personalization applicable to an active %s reference within results", async (referenceKind) => {
    const { searches } = setup();
    fireEvent.change(screen.getByLabelText("个性化排序"), { target: { value: "demote" } });
    fireEvent.click(screen.getByRole("button", { name: /^关键词$/ }));
    expect(screen.getByLabelText("个性化排序")).toBeEnabled();
    await search("door");
    fireEvent.click(screen.getByLabelText("在当前全部结果内搜索"));
    expect(screen.getByLabelText("个性化排序")).toBeDisabled();
    if (referenceKind === "internal") {
      fireEvent.click(screen.getByRole("button", { name: "选择 synthetic.wav" }));
      fireEvent.click(screen.getByRole("button", { name: "相似音效" }));
    } else {
      await chooseExternal();
    }
    await waitFor(() => expect(screen.getByRole("button", { name: "搜索" })).toBeEnabled());
    expect(searches().at(-1)).toMatchObject({ mode: "audio", personalization_mode: "demote", within_session: "session-1" });
    expect(searches().at(-1)).toHaveProperty(referenceKind === "internal" ? "reference_id" : "external_reference");
    expect(screen.getByLabelText("个性化排序")).toBeEnabled();
    expect(screen.getByLabelText("个性化排序")).toHaveValue("demote");
    fireEvent.click(screen.getByRole("button", { name: /^关键词$/ }));
    expect(screen.getByLabelText("个性化排序")).toBeDisabled();
  });
  it("defaults to focused, changes only the draft, and tolerates legacy diagnostics", async () => {
    const { searches } = setup();
    expect(screen.getByLabelText("检索策略")).toHaveValue("focused");
    fireEvent.click(screen.getByRole("button", { name: "库与索引" }));
    expect(screen.getByRole("status", { name: "检索筛选结果" })).toHaveTextContent("尚未执行");
    await search("door");
    expect(searches()[0]).toMatchObject({ retrieval_policy: { version: 1, mode: "focused" } });
    policy("auto");
    expect(searches()).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "库与索引" }));
    expect(screen.getByRole("status", { name: "检索筛选结果" })).toHaveTextContent("未提供筛选统计");
    await search("door");
    expect(searches().at(-1)).toMatchObject({ retrieval_policy: auto });
  });
  it("blocks invalid manual drafts for ordinary, resource and internal-reference searches", async () => {
    const { searches } = setup();
    await search("door");
    policy("manual", "");
    await search("invalid");
    fireEvent.click(screen.getByRole("button", { name: "☆ 收藏" }));
    fireEvent.click(screen.getByRole("button", { name: "选择 synthetic.wav" }));
    fireEvent.click(screen.getByRole("button", { name: "相似音效" }));
    expect(searches()).toHaveLength(1);
    expect(screen.getAllByRole("alert").some((item) => /-1.*1/.test(item.textContent ?? ""))).toBe(true);
    policy("manual", "1.1");
    await search("invalid too");
    expect(searches()).toHaveLength(1);
  });
  it("blocks an invalid manual draft for batch and external reference activation", async () => {
    const { searches } = setup();
    policy("manual", "");
    fireEvent.click(screen.getByRole("button", { name: "批量搜索" }));
    fireEvent.change(screen.getByLabelText("批量查询内容"), { target: { value: "metal\nwood" } });
    fireEvent.click(screen.getByRole("button", { name: "执行批量" }));
    await chooseExternal();
    expect(searches()).toHaveLength(0);
  });
  it("allows invalid disabled drafts to bypass keyword search and saves the executed all policy", async () => {
    const { searches, request } = setup();
    policy("manual", "");
    fireEvent.click(screen.getByRole("button", { name: "关键词" }));
    await search("words");
    expect(searches().at(-1)).toMatchObject({ mode: "keyword", query: "words" });
    expect(searches().at(-1)).not.toHaveProperty("retrieval_policy");
    expect(screen.getByLabelText("CLAP 相似度下限")).toHaveValue(null);
    expect(screen.getByLabelText("CLAP 相似度下限")).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "素材管理" }));
    fireEvent.change(screen.getByLabelText("保存搜索名称"), { target: { value: "keyword bypass" } });
    fireEvent.click(screen.getByRole("button", { name: "保存本次搜索" }));
    await waitFor(() => expect(request.mock.calls.some(([method]) => method === "save_search")).toBe(true));
    expect(request.mock.calls.find(([method]) => method === "save_search")?.[1]?.options).not.toHaveProperty("retrievalPolicy");
    fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
    fireEvent.click(screen.getByRole("button", { name: "混合" }));
    await search("ai words");
    expect(searches()).toHaveLength(1);
    expect(screen.getByLabelText("CLAP 相似度下限")).toHaveValue(null);
  });
  it("opens all resources as empty browsing without consuming the invalid AI draft", async () => {
    const { searches } = setup();
    await search("door");
    fireEvent.click(screen.getByLabelText("在当前全部结果内搜索"));
    policy("manual", "1.1");
    fireEvent.click(screen.getByRole("button", { name: "全部资源" }));
    await waitFor(() => expect(searches()).toHaveLength(2));
    expect(searches().at(-1)).toMatchObject({ query: "" });
    expect(searches().at(-1)).not.toHaveProperty("retrieval_policy");
    expect(searches().at(-1)).not.toHaveProperty("within_session");
    expect(screen.getByLabelText("CLAP 相似度下限")).toHaveValue(1.1);
    expect(screen.getByRole("form", { name: "搜索控制" })).toBeValid();
    fireEvent.click(screen.getByRole("button", { name: "全部资源" }));
    await waitFor(() => expect(searches()).toHaveLength(3));
    expect(searches().at(-1)).toMatchObject({ query: "", filters: expect.any(Object) });
    expect(searches().at(-1)).not.toHaveProperty("session_id");
    expect(screen.getByLabelText("CLAP 相似度下限")).toHaveValue(1.1);
    await search("ai again");
    expect(searches()).toHaveLength(3);
    expect(screen.getByLabelText("CLAP 相似度下限")).toHaveValue(1.1);
  });
  it("freezes keyword-batch bypass without discarding the invalid draft", async () => {
    const { searches } = setup();
    policy("manual", "");
    fireEvent.click(screen.getByRole("button", { name: "关键词" }));
    fireEvent.click(screen.getByRole("button", { name: "批量搜索" }));
    fireEvent.change(screen.getByLabelText("批量查询内容"), { target: { value: "metal\nwood" } });
    fireEvent.click(screen.getByRole("button", { name: "执行批量" }));
    await waitFor(() => expect(searches()).toHaveLength(2));
    expect(searches().every((params) => params.mode === "keyword" && !("retrieval_policy" in params))).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
    expect(screen.getByLabelText("CLAP 相似度下限")).toHaveValue(null);
  });
  it("keeps an invalid draft when an identical keyword bypass reuses an existing snapshot", async () => {
    const { searches } = setup();
    policy("manual", "");
    fireEvent.click(screen.getByRole("button", { name: "关键词" }));
    await search("words");
    await search("words");
    expect(searches()).toHaveLength(2);
    expect(searches().at(-1)).toEqual({ session_id: "session-1", offset: 0, limit: 200 });
    expect(screen.getByLabelText("检索策略")).toHaveValue("manual");
    expect(screen.getByLabelText("CLAP 相似度下限")).toHaveValue(null);
    fireEvent.click(screen.getByRole("button", { name: "混合" }));
    await search("ai words");
    expect(searches()).toHaveLength(2);
  });
  it.each(["-1", "0", "1"])("sends a finite numeric manual boundary %s without coercing zero", async (value) => {
    const { searches } = setup();
    policy("manual", value);
    await search("door");
    expect(searches().at(-1)?.retrieval_policy).toEqual({ version: 1, mode: "manual", threshold: Number(value) });
  });
  it("freezes executed policy for saving and uses snapshot-only paging", async () => {
    const { request, searches } = setup({ response: { hasMore: true } });
    policy("manual", ".3");
    await search("door");
    policy("auto");
    fireEvent.click(screen.getByRole("button", { name: "下一页" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "搜索" })).toBeEnabled());
    expect(searches().at(-1)).toEqual({ session_id: "session-1", limit: 200, offset: 200 });
    fireEvent.click(screen.getByRole("button", { name: "素材管理" }));
    fireEvent.change(screen.getByLabelText("保存搜索名称"), { target: { value: "frozen" } });
    fireEvent.click(screen.getByRole("button", { name: "保存本次搜索" }));
    await waitFor(() => expect(request).toHaveBeenCalledWith("save_search", expect.objectContaining({ options: expect.objectContaining({ retrievalPolicy: manual }) })));
    fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
    expect(screen.getByLabelText("检索策略")).toHaveValue("auto");
  });
  it("freezes batch policy despite edits while a request is pending", async () => {
    let finish!: () => void;
    const { searches } = setup({ before: async (params) => { if (params.query === "metal") await new Promise<void>((resolve) => { finish = resolve; }); } });
    await search("door");
    fireEvent.click(screen.getByLabelText("在当前全部结果内搜索"));
    policy("manual", ".3");
    fireEvent.click(screen.getByRole("button", { name: "批量搜索" }));
    fireEvent.change(screen.getByLabelText("批量查询内容"), { target: { value: "metal\nwood" } });
    fireEvent.click(screen.getByRole("button", { name: "执行批量" }));
    await waitFor(() => expect(searches().at(-1)?.query).toBe("metal"));
    policy("auto");
    await act(async () => { finish(); });
    fireEvent.click(screen.getByRole("button", { name: "批量搜索" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "执行批量" })).toBeEnabled());
    expect(searches().slice(1)).toEqual([expect.objectContaining({ query: "metal", within_session: "session-1", retrieval_policy: manual }), expect.objectContaining({ query: "wood", within_session: "session-1", retrieval_policy: manual })]);
    fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
    expect(screen.getByLabelText("检索策略")).toHaveValue("auto");
  });
  it("carries policy into internal/external references and resource filters", async () => {
    const { searches } = setup();
    await search("door");
    policy("manual", ".3");
    fireEvent.click(screen.getByRole("button", { name: "选择 synthetic.wav" }));
    fireEvent.click(screen.getByRole("button", { name: "相似音效" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "搜索" })).toBeEnabled());
    expect(searches().at(-1)).toMatchObject({ reference_id: 7, retrieval_policy: manual });
    fireEvent.click(screen.getByLabelText("在当前全部结果内搜索"));
    policy("auto");
    await chooseExternal();
    await waitFor(() => expect(screen.getByRole("button", { name: "搜索" })).toBeEnabled());
    expect(searches().at(-1)).toMatchObject({ external_reference: external, within_session: "session-2", retrieval_policy: auto });
    fireEvent.click(screen.getByRole("button", { name: "☆ 收藏" }));
    await waitFor(() => expect(searches().at(-1)?.within_session).toBe("session-3"));
    expect(searches().at(-1)).toMatchObject({ external_reference: external, retrieval_policy: auto, filters: expect.objectContaining({ favorite: true }) });
  });
  it("all policy remains constrained to an empty parent and never retries an expired child globally", async () => {
    const { searches, snapshots } = setup({ response: { results: [], total: 0 } });
    policy("auto");
    await search("door");
    fireEvent.click(screen.getByLabelText("在当前全部结果内搜索"));
    policy("all");
    await search("metal");
    expect(searches().at(-1)).toMatchObject({ within_session: "session-1" });
    expect(searches().at(-1)).not.toHaveProperty("retrieval_policy");
    snapshots.clear();
    expect(revealHistoryActions(screen.getByRole("group", { name: "搜索操作 metal" }))).toHaveFocus();
    fireEvent.click(screen.getByRole("button", { name: "恢复搜索 metal" }));
    await screen.findByRole("alert");
    expect(searches().filter((params) => !params.session_id)).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: "重新执行当前搜索" }));
    await waitFor(() => expect(searches().at(-1)).toMatchObject({ query: "metal", within_session: "session-1" }));
  });
  it("preserves the entire latest invalid manual draft across a late snapshot restore", async () => {
    let delay = false;
    let finish!: () => void;
    const { searches } = setup({ before: async (params) => { if (delay && params.session_id) await new Promise<void>((resolve) => { finish = resolve; }); } });
    policy("auto");
    await search("door");
    policy("manual", ".3");
    await search("wind");
    delay = true;
    expect(revealHistoryActions(screen.getByRole("group", { name: "搜索操作 door" }))).toHaveFocus();
    fireEvent.click(screen.getByRole("button", { name: "恢复搜索 door" }));
    await waitFor(() => expect(searches().at(-1)?.session_id).toBe("session-1"));
    policy("manual", "");
    await act(async () => { finish(); });
    expect(screen.getByLabelText("检索策略")).toHaveValue("manual");
    expect(screen.getByLabelText("CLAP 相似度下限")).toHaveValue(null);
    await search("new");
    expect(searches().filter((params) => !params.session_id)).toHaveLength(2);
  });
  it("resets a legacy restored policy to all and keeps keyword controls disabled", async () => {
    const { searches } = setup();
    policy("all");
    await search("legacy");
    policy("manual", ".3");
    await search("new");
    expect(revealHistoryActions(screen.getByRole("group", { name: "搜索操作 legacy" }))).toHaveFocus();
    fireEvent.click(screen.getByRole("button", { name: "恢复搜索 legacy" }));
    await waitFor(() => expect(screen.getByLabelText("检索策略")).toHaveValue("all"));
    policy("auto");
    fireEvent.click(screen.getByRole("button", { name: "关键词" }));
    expect(screen.getByLabelText("检索策略")).toBeDisabled();
    await search("words");
    expect(searches().at(-1)).toMatchObject({ mode: "keyword", retrieval_policy: auto });
  });
  it("preserves policy edit ownership even when the user changes away and back during restore", async () => {
    let delay = false;
    let finish!: () => void;
    const { searches } = setup({ before: async (params) => { if (delay && params.session_id) await new Promise<void>((resolve) => { finish = resolve; }); } });
    policy("manual", ".3");
    await search("door");
    policy("auto");
    await search("wind");
    delay = true;
    expect(revealHistoryActions(screen.getByRole("group", { name: "搜索操作 door" }))).toHaveFocus();
    fireEvent.click(screen.getByRole("button", { name: "恢复搜索 door" }));
    await waitFor(() => expect(searches().at(-1)?.session_id).toBe("session-1"));
    policy("all");
    policy("auto");
    await act(async () => { finish(); });
    expect(screen.getByLabelText("检索策略")).toHaveValue("auto");
    expect(screen.queryByLabelText("CLAP 相似度下限")).not.toBeInTheDocument();
  });
  it("owns an edit synchronously when a restore resolves before the next render", async () => {
    let delay = false;
    let finish!: () => void;
    const { searches } = setup({ before: async (params) => { if (delay && params.session_id) await new Promise<void>((resolve) => { finish = resolve; }); } });
    policy("auto");
    await search("door");
    policy("manual", ".3");
    await search("wind");
    delay = true;
    expect(revealHistoryActions(screen.getByRole("group", { name: "搜索操作 door" }))).toHaveFocus();
    fireEvent.click(screen.getByRole("button", { name: "恢复搜索 door" }));
    await waitFor(() => expect(searches().at(-1)?.session_id).toBe("session-1"));
    await act(async () => { policy("manual", ""); finish(); await Promise.resolve(); });
    expect(screen.getByLabelText("检索策略")).toHaveValue("manual");
    expect(screen.getByLabelText("CLAP 相似度下限")).toHaveValue(null);
  });
  it("restores saved/history policy and resets old saved queries without injecting all", async () => {
    const legacy = { query: "old", mode: "hybrid", sort: "relevance", filters: {} };
    const { searches } = setup({ organization: { ...emptyOrganization, savedSearches: [{ name: "legacy saved", options: legacy }, { name: "manual saved", options: { ...legacy, retrievalPolicy: manual } }], searchHistory: [{ usedAt: "2026-09-08T12:00:00Z", options: { ...legacy, query: "historical wind", retrievalPolicy: auto } }] } });
    fireEvent.click(screen.getByRole("button", { name: /素材管理/ }));
    fireEvent.click(await screen.findByRole("button", { name: /^manual saved/ }));
    await waitFor(() => expect(searches().at(-1)?.retrieval_policy).toEqual(manual));
    expect(screen.getByLabelText("CLAP 相似度下限")).toHaveValue(.3);
    fireEvent.click(screen.getByRole("button", { name: /素材管理/ }));
    fireEvent.click(screen.getByRole("button", { name: /^legacy saved/ }));
    await waitFor(() => expect(screen.getByRole("button", { name: "搜索" })).toBeEnabled());
    expect(searches().at(-1)).not.toHaveProperty("retrieval_policy");
    expect(screen.getByLabelText("检索策略")).toHaveValue("all");
    fireEvent.click(screen.getByRole("button", { name: /素材管理/ }));
    fireEvent.click(screen.getByText("搜索历史", { selector: "summary" }));
    fireEvent.click(screen.getByRole("button", { name: /historical wind/ }));
    await waitFor(() => expect(searches().at(-1)?.retrieval_policy).toEqual(auto));
  });
  it("reports executed snapshot counts, not a later draft's settings or human relevance", async () => {
    setup({ response: { retrieval: diagnostics } });
    policy("auto");
    await search("door");
    policy("manual", ".9");
    fireEvent.click(screen.getByRole("button", { name: "库与索引" }));
    const status = screen.getByRole("status", { name: "检索筛选结果" });
    expect(status).toHaveTextContent("候选 10");
    expect(status).toHaveTextContent("保留 3");
    expect(status).toHaveTextContent("排除 7");
    expect(status).toHaveTextContent("0.4");
    expect(status).not.toHaveTextContent("0.9");
    expect(status).toHaveTextContent("不是概率");
    expect(status).toHaveTextContent("不是人工");
  });
  it("explains pending and zero-admission snapshots without filling results", async () => {
    let finish!: () => void;
    setup({ before: async () => { await new Promise<void>((resolve) => { finish = resolve; }); }, response: { retrieval: { ...diagnostics, acceptedCount: 0, excludedCount: 10 }, results: [], total: 0 } });
    policy("auto");
    await act(async () => { fireEvent.submit(screen.getByRole("form", { name: "搜索控制" })); });
    fireEvent.click(screen.getByRole("button", { name: "库与索引" }));
    expect(screen.getByRole("status", { name: "检索筛选结果" })).toHaveTextContent("正在检索");
    await act(async () => { finish(); });
    expect(screen.getByRole("status", { name: "检索筛选结果" })).toHaveTextContent("本次筛选保留 0 条");
    fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
    expect(screen.queryByRole("button", { name: "选择 synthetic.wav" })).not.toBeInTheDocument();
  });
});

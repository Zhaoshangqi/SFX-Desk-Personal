import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import App from "./App";
import RetrievalStatus from "./RetrievalStatus";
import { createAppColumns, createResultView } from "./app-result-columns";
import type { RetrievalDiagnostics } from "./contracts";
import type { DesktopApi } from "./lib/backend";
import { emptyOrganization } from "./organization-model";
import { retrievalDraftFromPolicy, retrievalPolicyFromDraft } from "./search-model";

vi.mock("./WaveformPlayer", () => ({ default: () => null }));
afterEach(() => { cleanup(); localStorage.clear(); vi.restoreAllMocks(); });

it("distinguishes current fresh calibration defaults from explicit auto and preserves legacy all", () => {
  const columns = createAppColumns();
  expect(createResultView().retrievalDraft).toEqual({ mode: "focused", threshold: "" });
  expect(columns.focused().runtime.draftState.current.retrievalDraft.mode).toBe("focused");
  expect(retrievalPolicyFromDraft(createResultView().retrievalDraft)).toEqual({ version: 1, mode: "focused" });
  expect(retrievalDraftFromPolicy(undefined).mode).toBe("all");
  expect(retrievalDraftFromPolicy({ version: 1, mode: "all" }).mode).toBe("all");
  expect(retrievalPolicyFromDraft({ mode: "auto", threshold: "" })).toEqual({ version: 1, mode: "auto" });
  columns.dispose();
});

it.each(["all", "auto", "manual"])("top all-library submission keeps the explicitly selected %s policy", async (selection) => {
  localStorage.clear();
  let serial = 0;
  const request = vi.fn(async (method: string, _params: Record<string, unknown> = {}) => {
    if (method === "list_workspaces") return { workspaces: [], activeId: null };
    if (method === "search_result_facets") return null;
    if (method === "organization") return emptyOrganization;
    if (method === "jobs") return [];
    if (method === "facets") return { categories: [], history: [] };
    if (method === "health") return { files: 1, vectors: 1, freeBytes: 0, searchWarmup: { state: "running" }, annPreview: { state: "building" } };
    if (method === "search") return { sessionId: `fixture-${++serial}`, results: [], total: 0, hasMore: false, elapsedMs: 1, totalIsExact: true };
    return null;
  });
  const api = { request, listLibraries: async () => [{ id: "library", name: "Fixture", rootPath: "E:/fixture", fileCount: 1, failedCount: 0, status: "ready" }], inspectSoundSeekerIndex: async () => ({ detected: false, libraries: [] }), toAssetUrl: (path: string) => path } as unknown as DesktopApi;
  render(<App api={api} />);
  await waitFor(() => expect(request.mock.calls.some(([method]) => method === "search")).toBe(true));
  await act(async () => {});
  expect(screen.getByLabelText("检索策略")).toHaveValue("focused");
  await waitFor(() => expect(screen.getByLabelText("搜索引擎准备状态")).toHaveTextContent("语义搜索准备中"));
  expect(screen.getByLabelText("搜索引擎准备状态")).toHaveAttribute("title", expect.stringContaining("关键词搜索和素材浏览仍可用"));
  expect(screen.getByLabelText("近似预览加速索引状态")).not.toHaveTextContent("完整检索正常");
  fireEvent.change(screen.getByLabelText("素材库筛选"), { target: { value: "library" } });
  fireEvent.change(screen.getByLabelText("检索策略"), { target: { value: "auto" } });
  fireEvent.change(screen.getByLabelText("检索策略"), { target: { value: selection } });
  if (selection === "manual") fireEvent.change(screen.getByLabelText("CLAP 相似度下限"), { target: { value: ".3" } });
  fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: "蛛丝发射" } });
  fireEvent.submit(screen.getByRole("form", { name: "搜索控制" }));
  await waitFor(() => expect(request.mock.calls.some(([method, params]) => method === "search" && params?.query === "蛛丝发射")).toBe(true));
  const submitted = request.mock.calls.filter(([method, params]) => method === "search" && params?.query === "蛛丝发射").at(-1)?.[1];
  if (!submitted) throw new Error("Expected a submitted search request");
  expect(submitted).toMatchObject({ filters: {}, sort: "relevance", mode: "hybrid" });
  expect(submitted).not.toHaveProperty("within_session");
  expect(submitted).not.toHaveProperty("within_tree_node_id");
  if (selection === "all") expect(submitted).not.toHaveProperty("retrieval_policy");
  else expect(submitted.retrieval_policy).toEqual(selection === "auto" ? { version: 1, mode: "auto" } : { version: 1, mode: "manual", threshold: .3 });
});

it("reproduces an all-candidates header alongside generic algorithm text without an applied threshold", () => {
  const retrieval: RetrievalDiagnostics = { version: 1, algorithm: "clap-tail-v1", scoreDomain: "clap_similarity", requestedMode: "all", applied: false, reason: "all_candidates", threshold: null, candidateCount: 141638, semanticCandidateCount: 141638, semanticAcceptedCount: 141638, keywordCandidateCount: 0, acceptedCount: 141638, excludedCount: 0, keywordRetainedBelowThreshold: 0 };
  render(<RetrievalStatus retrieval={retrieval} pending={false} hasSnapshot />);
  const status = screen.getByRole("status", { name: "检索筛选结果" });
  expect(status).toHaveTextContent("本次请求：全部候选 · 未筛选");
  expect(status).toHaveTextContent(`保留 ${(141638).toLocaleString()}`);
  expect(status).toHaveTextContent("无适用阈值");
  fireEvent.click(screen.getByText("筛选说明"));
  expect(screen.getByText("全部候选：未应用语义筛选")).toBeVisible();
  expect(screen.getByText(/自研 clap-tail-v1/)).toBeVisible();
  expect(status).not.toHaveTextContent("本次请求：智能筛选");
  expect(retrieval).not.toHaveProperty("distribution");
});

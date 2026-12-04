import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import KeywordRefinementStatus from "./KeywordRefinementStatus";
import type { ExternalReference, KeywordRefinementDiagnostics, RetrievalDiagnostics } from "./contracts";

const diagnostics = {
  version: 1 as const,
  policy: "keyword-refinement-v1" as const,
  projectionPolicy: "soundseeker-fields-native-fallback-v1" as const,
  orderPolicy: "parent" as const,
  eligibleCount: 1300,
  matchedCount: 47,
  scoreOrigin: { mode: "semantic", query: "metal door", translatedQuery: null, personalizationMode: "boost" },
};

const inheritedRetrieval: RetrievalDiagnostics = {
  version: 1,
  algorithm: "clap-tail-v1",
  scoreDomain: "clap_similarity",
  requestedMode: "manual",
  applied: true,
  reason: "manual_threshold",
  threshold: 0.314159,
  candidateCount: 2000,
  semanticCandidateCount: 2000,
  semanticAcceptedCount: 1300,
  keywordCandidateCount: 0,
  acceptedCount: 1300,
  excludedCount: 700,
  keywordRetainedBelowThreshold: 0,
};

describe("keyword refinement provenance", () => {
  afterEach(cleanup);
  it("explains inherited order, scores and full eligible scope", () => {
    render(<KeywordRefinementStatus refinement={diagnostics} pending={false} />);
    const status = screen.getByRole("status", { name: "关键词细化结果" });
    expect(status).toHaveTextContent("1,300");
    expect(status).toHaveTextContent("47");
    expect(status).toHaveTextContent("沿用父结果顺序");
    expect(status).toHaveTextContent("不重新计算相关度");
    expect(status).toHaveTextContent("metal door");
  });
  it("distinguishes explicit display sorting from rescoring", () => {
    render(<KeywordRefinementStatus refinement={{ ...diagnostics, orderPolicy: "duration" }} pending={false} />);
    expect(screen.getByRole("status", { name: "关键词细化结果" })).toHaveTextContent("按时长显示");
    expect(screen.queryByText(/沿用父结果顺序/)).not.toBeInTheDocument();
  });
  it("labels an old snapshot while a new request is pending", () => {
    render(<KeywordRefinementStatus refinement={diagnostics} pending />);
    expect(screen.getByRole("status", { name: "关键词细化结果" })).toHaveTextContent("上次已执行");
  });
  it("identifies the inherited external audio reference by filename", () => {
    const externalReference: Omit<ExternalReference, "embedding"> = {
      version: 1,
      fileName: "metal-door-reference.wav",
      sha256: "a".repeat(64),
      modelSha256: "b".repeat(64),
      embeddingSpaceId: "clap-lora-v3",
      preprocessing: "clap-lora-v3-mean-10s-hop5-ffmpeg-v1",
      durationSeconds: 4,
    };
    const refinement: KeywordRefinementDiagnostics = {
      ...diagnostics,
      scoreOrigin: { ...diagnostics.scoreOrigin, mode: "audio", query: "", referenceId: null, externalReference },
    };
    render(<KeywordRefinementStatus refinement={refinement} pending={false} />);
    const status = screen.getByRole("status", { name: "关键词细化结果" });
    expect(status).toHaveTextContent("继承的历史参考音频：metal-door-reference.wav");
    expect(status).toHaveTextContent("不是本次筛选的活动参考音频");
  });
  it("shows the saved manual gate and boost policy as historical rather than applying the draft", () => {
    render(<KeywordRefinementStatus refinement={{
      ...diagnostics,
      scoreOrigin: { ...diagnostics.scoreOrigin, retrieval: inheritedRetrieval, personalizationPolicy: "usage-prior-v1" },
    }} pending={false} />);
    const provenance = screen.getByText(/继承的历史检索筛选（非本次应用）/);
    expect(provenance).not.toBeVisible();
    fireEvent.click(screen.getByText("筛选语法与分数来源"));
    expect(provenance).toBeVisible();
    const status = screen.getByRole("status", { name: "关键词细化结果" });
    expect(status).toHaveTextContent("原请求：指定相似度");
    expect(status).toHaveTextContent("原执行：已筛选");
    expect(status).toHaveTextContent("CLAP ≥ 0.314159");
    expect(status).toHaveTextContent("原候选 2,000 · 原保留 1,300 · 原排除 700");
    expect(screen.getByText(/继承的历史个性化（非本次应用）/)).toBeVisible();
    expect(status).toHaveTextContent("模式：常用浮上（boost）");
    expect(status).toHaveTextContent("策略：usage-prior-v1");
    expect(status).toHaveTextContent("本次关键词筛选不使用当前个性化草稿");
    expect(status).not.toHaveTextContent("冷门浮上（demote）");
  });
  it("retains an empty parent's historical gate explanation", () => {
    render(<KeywordRefinementStatus refinement={{
      ...diagnostics,
      eligibleCount: 0,
      matchedCount: 0,
      scoreOrigin: {
        ...diagnostics.scoreOrigin,
        retrieval: { ...inheritedRetrieval, threshold: 0.99, acceptedCount: 0, semanticAcceptedCount: 0, excludedCount: 2000 },
      },
    }} pending={false} />);
    const status = screen.getByRole("status", { name: "关键词细化结果" });
    expect(status).toHaveTextContent("继承的历史检索筛选（非本次应用）");
    expect(status).toHaveTextContent("原执行：已筛选");
    expect(status).toHaveTextContent("CLAP ≥ 0.99");
    expect(status).toHaveTextContent("原候选 2,000 · 原保留 0 · 原排除 2,000");
  });
  it.each([undefined, null])("keeps missing legacy retrieval diagnostics unknown (%s)", (retrieval) => {
    render(<KeywordRefinementStatus refinement={{
      ...diagnostics,
      scoreOrigin: { ...diagnostics.scoreOrigin, retrieval },
    }} pending={false} />);
    const status = screen.getByRole("status", { name: "关键词细化结果" });
    expect(status).toHaveTextContent("继承的历史检索筛选（非本次应用）：未知");
    expect(status).toHaveTextContent("不能判断是否应用筛选");
    expect(status).toHaveTextContent("策略：未知");
    expect(status).not.toHaveTextContent("原执行：未筛选");
    expect(status).not.toHaveTextContent("无适用阈值");
  });
  it.each([
    ["all", "全部候选", "neutral", "中性（neutral）"],
    ["auto", "智能筛选（自研）", "demote", "冷门浮上（demote）"],
  ] as const)("distinguishes a saved %s request from an unapplied gate", (requestedMode, requestLabel, personalizationMode, modeLabel) => {
    render(<KeywordRefinementStatus refinement={{
      ...diagnostics,
      scoreOrigin: {
        ...diagnostics.scoreOrigin,
        personalizationMode,
        retrieval: {
          ...inheritedRetrieval, requestedMode, applied: false, threshold: null,
          reason: requestedMode === "all" ? "all_candidates" : "semantic_unavailable",
          acceptedCount: 2000, excludedCount: 0,
        },
      },
    }} pending />);
    const status = screen.getByRole("status", { name: "关键词细化结果" });
    expect(status).toHaveTextContent(`原请求：${requestLabel}`);
    expect(status).toHaveTextContent("原执行：未筛选");
    expect(status).toHaveTextContent("无适用阈值");
    expect(status).toHaveTextContent(`模式：${modeLabel}`);
    expect(status).toHaveTextContent("继承的历史检索筛选（非本次应用）");
  });
});

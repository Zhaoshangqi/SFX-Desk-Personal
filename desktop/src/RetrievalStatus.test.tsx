import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import RetrievalStatus from "./RetrievalStatus";
import type { RetrievalDiagnostics } from "./contracts";

const retrieval: RetrievalDiagnostics = { version: 1, algorithm: "clap-tail-v1", scoreDomain: "clap_similarity", requestedMode: "auto", applied: true, reason: "auto_distribution", threshold: .4567, candidateCount: 64, semanticCandidateCount: 62, semanticAcceptedCount: 10, keywordCandidateCount: 4, acceptedCount: 12, excludedCount: 52, keywordRetainedBelowThreshold: 2, distribution: { count: 62, median: .1, mad: .02 } };

it("identifies recovered hybrid ranking separately from optional CLAP filtering", () => {
  render(<RetrievalStatus retrieval={{ ...retrieval, rankingAlgorithm: "native-bm25-clap-v1" }} pending={false} hasSnapshot />);
  fireEvent.click(screen.getByText("筛选说明"));
  expect(screen.getByText(/字段加权 BM25.*CLAP 门控融合/)).toBeVisible();
  expect(screen.queryByText(/与 RRF 分数不同/)).not.toBeInTheDocument();
});

it("keeps one compact primary line with short precision and collapsed detailed counts", () => {
  const precise = { ...retrieval, threshold: .456789123 };
  render(<RetrievalStatus retrieval={precise} pending={false} hasSnapshot />);
  const status = screen.getByRole("status", { name: "检索筛选结果" });
  const line = status.querySelector(".retrieval-status__line");
  expect(line).not.toBeNull();
  expect(line).toHaveTextContent("本次请求：智能筛选（自研）");
  expect(line).toHaveTextContent("已筛选");
  expect(line).toHaveTextContent("候选 64");
  expect(line).toHaveTextContent("保留 12");
  expect(line).toHaveTextContent("排除 52");
  expect(line).toHaveTextContent("0.4568");
  expect(line).not.toHaveTextContent("0.456789123");
  expect(screen.getByTitle("CLAP 精确下限：0.456789123")).toBeVisible();
  expect(precise.threshold).toBe(.456789123);
  const details = status.querySelector("details");
  expect(details).not.toHaveAttribute("open");
  expect(screen.getByText(/语义候选 62/)).not.toBeVisible();
  expect(screen.getByText(/不是概率/)).toBeVisible();
  expect(screen.getByText(/不是人工/)).toBeVisible();
  fireEvent.click(screen.getByText("筛选说明"));
  expect(screen.getByText(/语义候选 62/)).toBeVisible();
  expect(screen.getByText(/精确下限：0.456789123/)).toBeVisible();
});

it("keeps zero and fallback explanations visible when details are collapsed", () => {
  render(<RetrievalStatus retrieval={{ ...retrieval, requestedMode: "manual", reason: "semantic_unavailable", applied: false, threshold: null, acceptedCount: 0 }} pending={false} hasSnapshot />);
  expect(screen.getByText(/语义检索不可用/)).toBeVisible();
  expect(screen.getByText(/本次范围内返回 0 条/)).toBeVisible();
});

it("shows requested snapshot mode and effective status even when gating is bypassed", () => {
  render(<RetrievalStatus retrieval={{ ...retrieval, reason: "keyword_only", applied: false, threshold: null }} pending={false} hasSnapshot />);
  const status = screen.getByRole("status", { name: "检索筛选结果" });
  expect(status).toHaveTextContent("本次请求：智能筛选（自研）");
  expect(status).toHaveTextContent("未筛选");
  expect(status).toHaveTextContent("关键词检索");
  expect(status).toHaveTextContent("无适用阈值");
  expect(status).not.toHaveTextContent("0.4567");
});
it.each([
  ["semantic_unavailable", "语义检索不可用"], ["no_semantic_candidates", "范围内没有语义候选"], ["browse", "资源浏览"], ["all_candidates", "全部候选"], ["auto_small_sample", "小样本"], ["manual_threshold", "指定相似度"],
] as const)("explains backend reason %s without calculating a new threshold", (reason, explanation) => {
  render(<RetrievalStatus retrieval={{ ...retrieval, reason }} pending={false} hasSnapshot />);
  const status = screen.getByRole("status", { name: "检索筛选结果" });
  expect(status).toHaveTextContent(explanation);
  expect(status).toHaveTextContent("0.4567");
  expect(status).toHaveTextContent("关键词候选 4");
  expect(status).toHaveTextContent("阈值下仍保留的关键词 2");
});
it("keeps the old snapshot explicitly identified while a new request is pending", () => {
  render(<RetrievalStatus retrieval={retrieval} pending hasSnapshot />);
  expect(screen.getByRole("status", { name: "检索筛选结果" })).toHaveTextContent("以下仍为上次快照");
  expect(screen.getByRole("status", { name: "检索筛选结果" })).toHaveTextContent("保留 12");
});
it("does not pretend an empty bypassed browse was threshold-filtered", () => {
  render(<RetrievalStatus retrieval={{ ...retrieval, reason: "browse", applied: false, threshold: null, candidateCount: 0, acceptedCount: 0 }} pending={false} hasSnapshot />);
  expect(screen.getByRole("status", { name: "检索筛选结果" })).toHaveTextContent("本次范围内返回 0 条");
  expect(screen.getByRole("status", { name: "检索筛选结果" })).not.toHaveTextContent("本次筛选保留 0 条");
});

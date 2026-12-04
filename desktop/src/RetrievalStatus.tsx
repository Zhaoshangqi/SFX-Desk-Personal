import type { RetrievalDiagnostics } from "./contracts";

const reasons: Record<RetrievalDiagnostics["reason"], string> = {
  all_candidates: "全部候选：未应用语义筛选",
  keyword_only: "关键词检索：不应用语义筛选",
  browse: "资源浏览：不应用语义筛选",
  semantic_unavailable: "语义检索不可用：未应用语义筛选，保留后端回退结果",
  no_semantic_candidates: "范围内没有语义候选：无可用阈值",
  auto_distribution: "智能筛选（自研）：基于本次范围分布",
  auto_small_sample: "智能筛选（自研）：小样本使用绝对下限",
  manual_threshold: "指定相似度筛选",
  fast_threshold: "快速候选：CLAP 绝对下限0.20，不使用全库分布阈值",
};

export default function RetrievalStatus({ retrieval, pending, hasSnapshot }: { retrieval?: RetrievalDiagnostics; pending: boolean; hasSnapshot: boolean }) {
  const fallback = retrieval?.reason === "semantic_unavailable" || retrieval?.reason === "no_semantic_candidates";
  return <div className="retrieval-status" role="status" aria-label="检索筛选结果">
    <div className="retrieval-status__line">
      {pending ? <span>正在检索，新的筛选统计尚未返回。{hasSnapshot ? "以下仍为上次快照。" : ""}</span> : null}
      {retrieval ? <>
        <span>本次请求：{{ all: "全部候选", auto: "智能筛选（自研）", manual: "指定相似度", focused: "智能精选", fast: "快速搜索（近似候选）" }[retrieval.requestedMode]} · {retrieval.applied ? "已筛选" : "未筛选"} · 候选 {retrieval.candidateCount.toLocaleString()} · 保留 {retrieval.acceptedCount.toLocaleString()} · 排除 {retrieval.excludedCount.toLocaleString()} · <span title={retrieval.threshold !== null ? `CLAP 精确下限：${retrieval.threshold}` : undefined}>{retrieval.threshold !== null ? `CLAP ≥ ${retrieval.threshold.toFixed(4)}` : "无适用阈值"}</span></span>
        {retrieval.resultLimit && (retrieval.matchedBeforeLimit ?? 0) > retrieval.acceptedCount ? <span>筛选通过 {retrieval.matchedBeforeLimit?.toLocaleString()} 条；仅返回前 {retrieval.acceptedCount.toLocaleString()} 条。</span> : null}
        {fallback ? <span>{reasons[retrieval.reason]}</span> : null}
        {retrieval.acceptedCount === 0 ? <span>{retrieval.applied ? "本次筛选保留 0 条；不补齐" : "本次范围内返回 0 条"}</span> : null}
        <small>CLAP 不是概率；计数不是人工相关性。</small>
      </> : hasSnapshot ? <span>此快照未提供筛选统计（旧版后端）；不能判断是否应用筛选。</span> : !pending ? <span>尚未执行检索，筛选统计待返回。</span> : null}
    </div>
    {retrieval ? <details className="retrieval-status__details"><summary>筛选说明</summary>
      {!fallback ? <p>{reasons[retrieval.reason]}</p> : null}
      <p>语义候选 {retrieval.semanticCandidateCount.toLocaleString()} · 语义通过 {retrieval.semanticAcceptedCount.toLocaleString()} · 关键词候选 {retrieval.keywordCandidateCount.toLocaleString()} · 阈值下仍保留的关键词 {retrieval.keywordRetainedBelowThreshold.toLocaleString()}</p>
      {retrieval.rankingAlgorithm === "native-bm25-clap-v1" ? <p>排序：字段加权 BM25 + CLAP 门控融合（native-bm25-clap-v1）。上面的可选 CLAP 筛选独立于排序；全部候选模式不截断结果。</p> : <p>自研 clap-tail-v1 · 原始 CLAP 相似度，与 RRF 分数不同{retrieval.threshold !== null ? ` · 精确下限：${retrieval.threshold}` : ""}。这是独立启发式，不是已知的原版算法。</p>}
      <p>统计来自已执行快照；修改草稿后提交新搜索才生效。0 条不会补齐；请检查范围、查询和后端警告。降低下限仍不会突破父快照范围。</p>
    </details> : null}
  </div>;
}

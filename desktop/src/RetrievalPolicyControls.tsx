import { retrievalPolicyFromDraft, type RetrievalPolicyDraft } from "./search-model";

interface Props { draft: RetrievalPolicyDraft; keywordOnly: boolean; browsing: boolean; onChange(value: RetrievalPolicyDraft): void }

export default function RetrievalPolicyControls({ draft, keywordOnly, browsing, onChange }: Props) {
  let error = "";
  const inapplicable = keywordOnly || browsing;
  try { retrievalPolicyFromDraft(draft); } catch (reason) { error = reason instanceof Error ? reason.message : String(reason); }
  return <div className="retrieval-controls">
    <label>检索 <select aria-label="检索策略" value={draft.mode} disabled={keywordOnly} onChange={(event) => onChange({ ...draft, mode: event.target.value as RetrievalPolicyDraft["mode"] })} title="默认智能精选：自动筛选后保留排名最高的2000条。全部候选可完整检索但较慢。筛选公式为自研；旧历史保持原策略。">
      <option value="focused">完整搜索 · 智能精选</option><option value="all">全部候选（较慢）</option><option value="auto">智能筛选（不限条数）</option><option value="manual">指定相似度</option>
    </select></label>
    {draft.mode === "fast" && !inapplicable ? <small>近似候选 · 最多2000条 · 可能漏检；索引未就绪时回退完整搜索</small> : null}
    {draft.mode === "manual" ? <label>下限 <input type="number" aria-label="CLAP 相似度下限" aria-invalid={Boolean(error)} aria-describedby={error ? "retrieval-draft-error" : undefined} min={inapplicable ? undefined : -1} max={inapplicable ? undefined : 1} step="any" required={!inapplicable} title="有效 CLAP 相似度下限为 -1 到 1；草稿不影响已执行快照" value={draft.threshold} disabled={keywordOnly} onChange={(event) => onChange({ ...draft, threshold: event.target.value })} /></label> : null}
    {keywordOnly ? <small>关键词模式不应用语义筛选；保留策略草稿</small> : null}
    {error ? <small id="retrieval-draft-error" role={inapplicable ? "note" : "alert"}>{inapplicable ? "下限草稿无效：本次关键词 / 空查询浏览不使用；返回 AI 查询前请修正为 -1 到 1。" : error}</small> : null}
  </div>;
}

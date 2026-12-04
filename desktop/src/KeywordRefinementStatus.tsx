import type { KeywordRefinementDiagnostics } from "./contracts";

const orders = { parent: "沿用父结果顺序", name: "按名称显示", duration: "按时长显示", random: "按随机顺序显示" };
const retrievalModes = { all: "全部候选", auto: "智能筛选（自研）", manual: "指定相似度", focused: "智能精选", fast: "快速搜索（近似）" };
const personalizationModes: Record<string, string> = { neutral: "中性", boost: "常用浮上", demote: "冷门浮上" };

export default function KeywordRefinementStatus({ refinement, pending }: { refinement: KeywordRefinementDiagnostics; pending: boolean }) {
  const origin = refinement.scoreOrigin;
  const retrieval = origin.retrieval;
  return <div className="retrieval-status" role="status" aria-label="关键词细化结果">
    <p>{pending ? "上次已执行 · " : ""}关键词筛选：符合当前条件 {refinement.eligibleCount.toLocaleString()} 条 → 匹配 {refinement.matchedCount.toLocaleString()} 条。{orders[refinement.orderPolicy]}，不重新计算相关度。</p>
    <details><summary>筛选语法与分数来源</summary>
    {origin.externalReference?.fileName ? <p>继承的历史参考音频：{origin.externalReference.fileName}；不是本次筛选的活动参考音频。</p> : null}
    <p>继承的历史检索筛选（非本次应用）：{retrieval ? <>
      原请求：{retrievalModes[retrieval.requestedMode]} · 原执行：{retrieval.applied ? "已筛选" : "未筛选"} · {retrieval.threshold !== null ? `CLAP ≥ ${retrieval.threshold}` : "无适用阈值"} · 原候选 {retrieval.candidateCount.toLocaleString()} · 原保留 {retrieval.acceptedCount.toLocaleString()} · 原排除 {retrieval.excludedCount.toLocaleString()}
    </> : "未知（父快照未提供筛选统计，不能判断是否应用筛选）"}。</p>
    <p>继承的历史个性化（非本次应用）：模式：{origin.personalizationMode ? `${personalizationModes[origin.personalizationMode] || "未知模式"}（${origin.personalizationMode}）` : "未知"} · 策略：{origin.personalizationPolicy || "未知"}。本次关键词筛选不使用当前个性化草稿。</p>
      <p>空格连接必需词，or 或逗号表示任选，-wood 表示排除 wood；双引号表示短语，metal* 表示前缀。按完整父结果筛选，不重新运行 CLAP 或施加个性化权重。</p>
      <p>分数来源：{origin.query || (origin.mode === "audio" ? "音频相似结果" : "父结果浏览")}。原始关键词/CLAP 分数与综合分数全部保留，不是本次筛选重新评分。</p>
      {origin.translatedQuery ? <p>原查询译文：{origin.translatedQuery}</p> : null}
      <p>独立实现 keyword-refinement-v1；原始导入字段与本地索引字段采用明确投影，不匹配文件夹路径。全库关键词搜索仍使用原有全文检索语法。</p>
    </details>
  </div>;
}

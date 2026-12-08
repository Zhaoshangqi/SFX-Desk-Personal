import { useEffect, useState } from "react";
import type { DesktopApi } from "./lib/backend";
import "./styles/result-categories.css";

const collapsedLimit = 5;

interface CategoryCounts {
  total: number;
  categories: { category: string; categoryZh?: string; count: number }[];
  uncategorized: number;
}

export default function ResultCategories({ api, sessionId, treeNodeId, total, language, pending, revision = 0, onCategory }: {
  api: DesktopApi;
  sessionId?: string;
  treeNodeId?: string;
  total: number;
  language: "zh" | "en";
  pending: boolean;
  revision?: number;
  onCategory: (category: string) => void;
}) {
  const [retry, setRetry] = useState(0);
  const [expandedKey, setExpandedKey] = useState<string | null>(null);
  const liveSession = treeNodeId ? undefined : sessionId;
  const key = `${liveSession ?? ""}:${treeNodeId ?? ""}:${total}:${revision}`;
  const [result, setResult] = useState<{ api: DesktopApi; key: string; data?: CategoryCounts; error?: string; unsupported?: boolean } | null>(null);
  const current = result?.api === api && result.key === key ? result : null;
  useEffect(() => {
    if (!api.request || (!liveSession && !treeNodeId) || pending) return;
    let active = true;
    const timer = setTimeout(() => {
      void api.request!<CategoryCounts | null>("search_result_facets", treeNodeId ? { tree_node_id: treeNodeId } : { session_id: liveSession })
        .then((data) => {
          if (!active) return;
          if (data === null || data === undefined) { setResult({ api, key, unsupported: true }); return; }
          if (!Number.isSafeInteger(data.total) || data.total !== total || !Array.isArray(data.categories)
            || !Number.isSafeInteger(data.uncategorized) || data.uncategorized < 0
            || data.categories.some((item) => !item.category || !Number.isSafeInteger(item.count) || item.count < 0)
            || data.categories.reduce((sum, item) => sum + item.count, data.uncategorized) !== total) throw new Error("分类统计与当前结果不一致，请重新读取分类");
          setResult({ api, key, data });
        }).catch((reason) => { if (active) setResult({ api, key, error: String(reason) }); });
    }, 100);
    return () => { active = false; clearTimeout(timer); };
  }, [api, liveSession, treeNodeId, total, retry, pending, revision]);
  if (!api.request || (!sessionId && !treeNodeId) || current?.unsupported) return null;
  const expanded = expandedKey === key;
  const categories = current?.data?.categories ?? [];
  const visible = expanded ? categories : categories.slice(0, collapsedLimit);
  const showMore = categories.length > collapsedLimit;
  return <section className={`result-categories${expanded ? " result-categories--expanded" : ""}${current?.error ? " result-categories--error" : ""}`} aria-label="结果分类标签" aria-busy={pending || !current}>
    <span className="workbench-visually-hidden">{total.toLocaleString()} 条</span>
    {current?.error ? <><span role="status">{current.error}</span><button type="button" className="quiet-button" onClick={() => { setResult(null); setRetry((value) => value + 1); }} disabled={pending}>重试结果分类</button></> : null}
    {visible.map((item) => {
      const label = language === "zh" ? item.categoryZh || item.category : item.category;
      return <button type="button" key={item.category} disabled={pending} title={label === item.category ? label : `${label} · ${item.category}`} aria-label={`筛选${label} ${item.count}条`} onClick={() => onCategory(item.category)}>{label} <span>{item.count.toLocaleString()}</span></button>;
    })}
    {current?.data?.uncategorized ? <button type="button" disabled={pending} aria-label={`筛选未分类 ${current.data.uncategorized}条`} onClick={() => onCategory("__uncategorized__")}>未分类 <span>{current.data.uncategorized.toLocaleString()}</span></button> : null}
    {showMore ? <button type="button" className="result-categories__more" aria-expanded={expanded} aria-label={expanded ? "收起分类" : "更多分类"} onClick={() => setExpandedKey(expanded ? null : key)}>{expanded ? "收起" : `更多 ${categories.length - visible.length}`}</button> : null}
    {!current ? <span className="result-categories__pending">{pending ? "等待搜索完成" : "正在读取完整结果分类…"}</span> : null}
  </section>;
}

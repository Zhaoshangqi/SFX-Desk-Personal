import type { SearchOptions } from "./organization-model";

const labels: Record<string, string> = { libraryId: "音效库", libraryIds: "工作区范围", pathPrefix: "路径", ucs: "分类", ucsCategory: "结果分类", favorite: "仅收藏", tag: "标签", playlistId: "列表", extension: "格式", channels: "声道", minDuration: "最短秒数", maxDuration: "最长秒数" };

export default function SearchScopeBar({ options, pending, locked, withinResults, scopeTotal, resultTotal, libraryNames, categoryNames, onRemove, onReset }: {
  options: SearchOptions | null;
  pending: boolean;
  locked?: boolean;
  withinResults: boolean;
  scopeTotal?: number | null;
  resultTotal?: number;
  libraryNames: ReadonlyMap<string, string>;
  categoryNames: ReadonlyMap<string, string>;
  onRemove: (key: string) => void;
  onReset: () => void;
}) {
  const entries = Object.entries(options?.filters ?? {}).filter(([, value]) => value !== "" && value !== null && value !== false);
  return <section className="search-scope" aria-label="当前生效条件" aria-busy={pending}>
    <span className="search-scope__label">{pending ? "当前仍显示" : "当前范围"}</span>
    {!locked || !entries.length ? <span className={withinResults ? "search-scope__within" : undefined}>{withinResults ? "父结果内" : Array.isArray(options?.filters.libraryIds) ? "已选音效库" : "全部素材库"}</span> : null}
    {withinResults && scopeTotal != null && resultTotal != null ? <span className="search-scope__counts" title="父结果总数 → 本次匹配数">{scopeTotal.toLocaleString()} → {resultTotal.toLocaleString()} 条</span> : null}
    {options?.query ? <span className="search-scope__query" title={options.query}>{options.query}</span> : null}
    {entries.map(([key, value]) => {
      const label = labels[key] || key;
      if (key === "libraryIds" && Array.isArray(value)) {
        const names = value.map((id) => libraryNames.get(id) || id).join("、") || "0 个库";
        return <span key={key} className="scope-chip" title={`工作区范围：${names}`}>工作区范围：{names}</span>;
      }
      const display = key === "libraryId" ? libraryNames.get(String(value)) || String(value) : key === "ucs" ? categoryNames.get(String(value)) || String(value) : key === "ucsCategory" ? value === "__uncategorized__" ? "未分类" : categoryNames.get(`category:${String(value)}`) || String(value) : value === true ? "" : String(value);
      if (locked) return <span className="scope-chip" key={key} title={`${label}：${display}`}>{label}{display ? `：${display}` : ""}</span>;
      return <button type="button" className="scope-chip" key={key} aria-label={`清除${label}筛选`} title={`${label}：${display}`} disabled={pending} onClick={() => onRemove(key)}>{label}{display ? `：${display}` : ""}<span aria-hidden="true">×</span></button>;
    })}
    {!locked && (entries.length || withinResults) ? <button type="button" className="quiet-button" onClick={onReset} disabled={pending}>{Array.isArray(options?.filters.libraryIds) ? "重置到当前工作区" : "重置为全部素材"}</button> : null}
  </section>;
}

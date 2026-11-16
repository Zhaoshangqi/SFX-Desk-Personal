import type { SearchProgress } from "./progressive-search";
import type { CSSProperties } from "react";
import { fileCategoryLabel } from "./category-language";

const cellStyle: CSSProperties = { padding: "6px 10px", height: 31, textAlign: "left", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", borderBottom: "1px solid var(--line)" };
const headingStyle: CSSProperties = { ...cellStyle, position: "sticky", top: 0, background: "var(--surface-2)", color: "var(--text-muted)", fontWeight: 500 };

export default function ProgressiveSearchPreview({ progress, onCancel, categoryNames }: { progress: SearchProgress; onCancel: () => void; categoryNames?: ReadonlyMap<string, string> }) {
  const finalizing = !progress.approximate && progress.stage === "finalizing";
  return <section aria-label="临时搜索预览" className="result-pane result-pane--focused" style={{ flex: "0 0 auto", minWidth: 0, background: "var(--surface-1)" }}>
    <header className="result-pane__toolbar"><strong>临时{progress.approximate ? "近似" : "候选"}预览 · 只读</strong><button type="button" className="quiet-button" onClick={onCancel}>取消当前搜索</button></header>
    <p role="status" style={{ margin: "6px 10px", fontSize: 12, color: "var(--text-muted)" }}>{finalizing ? "排序已完成，正在保存完整结果。" : progress.approximate ? "完整搜索仍在运行；近似候选可能遗漏或重新排序。" : "完整搜索仍在运行；当前仅显示临时候选。"}收到完整结果后自动替换。</p>
    <p style={{ margin: "6px 10px", fontSize: 12, color: "var(--text-faint)" }}>暂示 {progress.results.length} 条 · 总数未知 · 暂不支持试听、筛选、导出或翻页。</p>
    <div style={{ overflow: "auto", maxHeight: "32vh", minHeight: 32 }}>
      <table aria-label="临时候选素材" style={{ width: "100%", tableLayout: "fixed", borderCollapse: "collapse", fontSize: 12, color: "var(--text)" }}>
        <colgroup><col /><col style={{ width: "28%" }} /><col style={{ width: 76 }} /></colgroup>
        <thead><tr><th scope="col" style={headingStyle}>名称</th><th scope="col" style={headingStyle}>分类</th><th scope="col" style={headingStyle}>时长</th></tr></thead>
        <tbody>{progress.results.map((file) => <tr key={file.id}>
          <td style={cellStyle} title={file.path}>{file.fileName}</td>
          <td style={{ ...cellStyle, color: "var(--text-muted)" }} title={fileCategoryLabel(file, categoryNames)}>{fileCategoryLabel(file, categoryNames)}</td>
          <td style={cellStyle}>{file.durationMs == null || !Number.isFinite(file.durationMs) ? "—" : `${(file.durationMs / 1000).toFixed(2)} s`}</td>
        </tr>)}</tbody>
      </table>
    </div>
  </section>;
}

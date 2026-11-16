import { useRef, useState } from "react";
import type { DesktopApi } from "./lib/backend";
import "./styles/backup.css";

interface LibraryIdentity { id: string; name: string; root_path: string }
interface RestorePreview {
  token: string; mode: string; canRestore: boolean; missingCount: number;
  missing: { kind: string; path: string; target?: string; reason: string }[];
  counts: Record<string, number>; currentCounts: Record<string, number>; conflicts: Record<string, number>;
  libraries: LibraryIdentity[]; targetLibraries: LibraryIdentity[];
}
const labels: Record<string, string> = { favorites: "收藏与备注", file_tags: "标签", collections: "文件夹与列表", playlist_items: "列表成员", library_favorites: "库收藏", saved_searches: "保存搜索", app_settings: "应用设置", layer_projects: "分层项目", effect_presets: "效果预设" };

export default function BackupPanel({ api, onChanged }: { api: DesktopApi; onChanged(): Promise<void> }) {
  const [destination, setDestination] = useState("");
  const [path, setPath] = useState("");
  const [mode, setMode] = useState("merge");
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [catalog, setCatalog] = useState<{ libraries: LibraryIdentity[]; targetLibraries: LibraryIdentity[] } | null>(null);
  const [preview, setPreview] = useState<RestorePreview | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const active = useRef(false);
  const invalidate = () => { setPreview(null); setConfirmed(false); setNotice(""); setError(""); };
  const changeFile = (value: string) => { setPath(value); setMapping({}); setCatalog(null); invalidate(); };
  const run = async (operation: () => Promise<void>) => {
    if (active.current) return;
    active.current = true; setBusy(true); setError(""); setNotice("");
    try { await operation(); } catch (reason) { setError(String(reason)); }
    finally { active.current = false; setBusy(false); }
  };
  const inspect = () => run(async () => {
    setPreview(null); setConfirmed(false);
    const result = await api.request!<RestorePreview>("preview_personal_restore", { path: path.trim(), mode, library_map: mapping });
    setPreview(result); setCatalog(result);
  });
  const restore = () => run(async () => {
    if (!preview?.canRestore || !confirmed) return;
    const result = await api.request!<{ recoveryPath: string; alreadyApplied: boolean }>("restore_personal_backup", { token: preview.token, confirmed: true });
    setPreview(null); setConfirmed(false);
    setNotice(`恢复已完成。恢复前的个人记录已保存到：${result.recoveryPath}。已打开的分层项目请重新载入。`);
    try { await onChanged(); } catch (reason) { setError(`恢复已提交，但界面刷新失败；请刷新记录。${String(reason)}`); }
  });
  return <details className="backup-panel">
    <summary>个人记录备份与恢复</summary>
    <p>保存收藏、标签、文件夹/列表、保存搜索、应用设置、分层项目与效果预设。不包含源音频、模型、向量索引、历史记录和试听缓存。</p>
    <fieldset disabled={busy}>
      <div className="backup-export">
        <label>备份目录<input aria-label="备份目录" value={destination} placeholder="E:\个人备份" onChange={(event) => setDestination(event.target.value)} /></label>
        {api.chooseExport ? <button className="quiet-button" onClick={() => { void run(async () => { const selected = await api.chooseExport!(); if (selected) setDestination(selected); }); }}>选择备份目录</button> : null}
        <button className="quiet-button" disabled={!destination.trim()} onClick={() => { void run(async () => { const result = await api.request!<{ path: string; bytes: number }>("export_personal_backup", { destination: destination.trim() }); setNotice(`备份已写入并校验：${result.path}（${result.bytes.toLocaleString()} 字节）`); }); }}>导出个人备份</button>
      </div>
      <label>恢复文件路径<input aria-label="恢复文件路径" value={path} placeholder="选择 .sfxbackup 文件" onChange={(event) => changeFile(event.target.value)} /></label>
      <div className="backup-actions">
        {api.chooseBackup ? <button className="quiet-button" onClick={() => { void run(async () => { const selected = await api.chooseBackup!(); if (selected) changeFile(selected); }); }}>选择备份文件</button> : null}
        <label>恢复方式<select aria-label="恢复方式" value={mode} onChange={(event) => { setMode(event.target.value); invalidate(); }}><option value="merge">合并 · 冲突保留当前记录</option><option value="replace">替换 · 用备份还原个人记录</option></select></label>
        <button className="quiet-button" disabled={!path.trim()} onClick={() => { void inspect(); }}>预览恢复</button>
      </div>
      <p className={mode === "replace" ? "backup-warning" : ""}>{mode === "replace" ? "替换会移除当前所有上述个人记录，再写入备份。不会删除音频、索引或运行任务。执行前自动保留恢复前备份。" : "合并时标签和列表成员取合集；相同 ID 或名称发生冲突时保留当前内容，补入其他新记录。执行前自动保留恢复前备份。"}</p>
      {catalog?.libraries.length ? <details className="backup-mapping"><summary>素材库路径映射（换盘或重新建库时使用）</summary><p>默认按原路径匹配。若库根已移动，请选择对应的新库后重新预览；不会移动音频或修改库路径。引用匹配使用路径、大小及已知修改时间，不代表重新校验了音频内容哈希。</p>{catalog.libraries.map((library) => <label key={library.id}>{library.name}<small>{library.root_path}</small><select aria-label={`映射素材库 ${library.name}`} value={mapping[library.id] || ""} onChange={(event) => { const next = { ...mapping }; if (event.target.value) next[library.id] = event.target.value; else delete next[library.id]; setMapping(next); invalidate(); }}><option value="">自动按原路径匹配</option>{catalog.targetLibraries.map((target) => <option key={target.id} value={target.id}>{target.name} · {target.root_path}</option>)}</select></label>)}</details> : null}
      {preview ? <section className="backup-preview" aria-label="恢复预览结果">
        <h3>恢复预览 · {preview.canRestore ? "素材引用已匹配" : `有 ${preview.missingCount} 项未匹配，暂不能恢复`}</h3>
        <table><thead><tr><th>记录类型</th><th>备份</th><th>当前</th><th>冲突</th></tr></thead><tbody>{Object.entries(preview.counts).map(([table, count]) => <tr key={table}><th>{labels[table] || table}</th><td>{count}</td><td>{preview.currentCounts[table] || 0}</td><td>{preview.conflicts[table] || 0}</td></tr>)}</tbody></table>
        {preview.missing.length ? <div className="backup-missing"><p>请先扫描相应素材库或调整映射后重新预览，不会跳过这些记录。最多展示前 100 项。</p>{preview.missing.map((item, index) => <p key={`${item.path}-${index}`}><strong>{item.path}</strong><span>{item.reason}</span>{item.target ? <small>匹配目标：{item.target}</small> : null}</p>)}</div> : null}
        <label className="backup-confirm"><input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} />我已检查恢复方式、冲突与素材匹配</label>
        <button className="quiet-button" disabled={!preview.canRestore || !confirmed} onClick={() => { void restore(); }}>确认执行恢复</button>
      </section> : null}
    </fieldset>
    {busy ? <p role="status">正在处理个人记录，请勿关闭程序…</p> : null}
    {error ? <p role="alert" className="error-banner">{error}</p> : null}
    {notice ? <p role="status" className="backup-notice">{notice}</p> : null}
  </details>;
}

import { useId, useRef, useState, type ComponentProps } from "react";
import SearchTree from "./SearchTree";
import HistoryActionMenu, { HistoryMenuScope } from "./HistoryActionMenu";
import "./styles/search-history.css";

type Props = ComponentProps<typeof SearchTree> & { onDeleteMany?: (ids: string[]) => Promise<boolean | void> };

export default function SearchHistoryDrawer(props: Props) {
  const headingId = useId();
  const summaryId = useId();
  const [selected, setSelected] = useState<Set<string> | null>(null);
  const [pending, setPending] = useState<{ roots: string[]; affected: Set<string> } | null>(null);
  const [busy, setBusy] = useState(false);
  const deleting = useRef(false);
  const [error, setError] = useState("");
  const nodes = props.state.nodes;
  const disabled = busy || nodes.some((node) => node.deleting) || ["loading", "failed"].includes(props.state.status);
  const scope = (ids: string[]) => {
    const affected = new Set(nodes.filter((node) => ids.includes(node.id)).map((node) => node.id));
    let changed = true;
    while (changed) {
      changed = false;
      for (const node of nodes) if (node.parentId && affected.has(node.parentId) && !affected.has(node.id)) { affected.add(node.id); changed = true; }
    }
    return { roots: nodes.filter((node) => affected.has(node.id) && (!node.parentId || !affected.has(node.parentId))).map((node) => node.id), affected };
  };
  const execute = async (ids: string[]) => {
    if (deleting.current || disabled) return;
    deleting.current = true;
    setBusy(true); setError("");
    try {
      if (props.onDeleteMany && ids.length > 1) {
        if (await props.onDeleteMany(ids) === false) throw new Error("部分记录未删除，请重试；已删除记录不会恢复。");
      } else {
        for (const id of ids) if (await props.onDelete(id) === false) throw new Error("部分记录未删除，请重试；已删除记录不会恢复。");
      }
      setPending(null); setSelected(null);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
      setPending(null);
    } finally { deleting.current = false; setBusy(false); }
  };
  const requestDelete = (ids: string[], confirm = false) => {
    if (disabled || deleting.current) return;
    const planned = scope(ids);
    if (!planned.roots.length) return;
    setError("");
    if (confirm || planned.affected.size > 1) setPending(planned);
    else void execute(planned.roots);
  };
  const confirmDelete = () => {
    const current = scope(pending?.roots ?? []);
    if (pending && [...current.affected].some((id) => !pending.affected.has(id))) {
      setPending(current); setError("子搜索记录已变化，请核对新的删除数量后再次确认。"); return;
    }
    void execute(current.roots);
  };
  const failed = props.state.nodes.filter((node) => node.persistence === "failed" || node.persistence === "retryable").length;
  const saving = props.state.nodes.filter((node) => node.persistence === "saving").length;
  const status = props.state.status === "failed" ? "加载失败，请重试" : props.state.error ? "存储异常" : props.state.status === "loading" ? "加载中" : failed ? `${failed} 条待重试` : saving ? `${saving} 条保存中` : props.state.status === "unsupported" ? "本次临时记录" : "";
  const showStatus = Boolean(status && status !== "本次临时记录");
  return <HistoryMenuScope><section className="search-history" aria-labelledby={headingId} aria-describedby={summaryId}>
    <header className="search-history__heading">
      <h2 id={headingId}>搜索记录</h2>
      <span id={summaryId} role="status" aria-label="搜索历史摘要" title={status} className={showStatus ? "" : "search-tree-sr-only"}>{props.state.nodes.length.toLocaleString()} 条{status ? ` · ${status}` : ""}</span>
      <HistoryActionMenu label="搜索记录管理" groupLabel="搜索记录管理操作">
        <button type="button" className="quiet-button" disabled={disabled || !nodes.length} onClick={() => { setSelected(selected ? null : new Set()); setPending(null); }}>{selected ? "退出多选" : "批量删除"}</button>
        <button type="button" className="quiet-button history-menu-danger" disabled={disabled || !nodes.length} onClick={() => requestDelete(nodes.map((node) => node.id), true)}>清空记录</button>
      </HistoryActionMenu>
    </header>
    {selected ? <div className="search-history__toolbar">
      <button type="button" className="quiet-button" disabled={disabled} onClick={() => setSelected(new Set(nodes.map((node) => node.id)))}>全选</button>
      <button type="button" className="quiet-button" disabled={disabled || !nodes.some((node) => selected.has(node.id))} onClick={() => requestDelete([...selected], true)}>删除所选</button>
      <span>已选 {nodes.filter((node) => selected.has(node.id)).length} 条</span>
    </div> : null}
    {pending ? <div className="search-history__confirm" role="group" aria-label="确认删除搜索记录">
      <span>删除 {pending.affected.size} 条搜索记录（包含子搜索），不删除音频素材。</span>
      <button type="button" className="quiet-button" disabled={busy} onClick={confirmDelete}>{busy ? "删除中…" : "确认删除"}</button>
      <button type="button" className="quiet-button" disabled={busy} onClick={() => setPending(null)}>取消删除</button>
    </div> : null}
    {error ? <p role="alert" className="error-banner">{error}</p> : null}
    <div className="search-history__scroll" role="region" aria-label="搜索记录列表" tabIndex={0}>
      <SearchTree {...props} compact deleteDisabled={disabled || Boolean(pending)} onDelete={(id) => requestDelete([id])} selectedIds={selected ?? undefined} onSelect={(id) => setSelected((previous) => { const next = new Set(previous); if (next.has(id)) next.delete(id); else next.add(id); return next; })} />
    </div>
  </section></HistoryMenuScope>;
}

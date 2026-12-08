import { useRef, useState } from "react";
import type { SearchNodeUpdate } from "./contracts";
import { searchNodeLabel, type SearchNode } from "./search-model";
import type { SearchTreeState } from "./search-tree-controller";
import HistoryActionMenu from "./HistoryActionMenu";

interface Props {
  state: SearchTreeState;
  activeId: string | null;
  searching: boolean;
  onRestore: (node: SearchNode) => void;
  onActivate?: (node: SearchNode) => void;
  onRefresh: (node: SearchNode) => void;
  onUpdate: (id: string, patch: SearchNodeUpdate) => void;
  onRetry: (id: string) => void;
  onReload: () => void;
  onDelete: (id: string) => void | Promise<boolean | void>;
  selectedIds?: Set<string>;
  onSelect?: (id: string) => void;
  deleteDisabled?: boolean;
  onOpenColumn?: (node: SearchNode) => void;
  columnCursors?: { id: string; name: string; nodeId: string | null; focused: boolean }[];
  compact?: boolean;
}

interface EntryProps {
  node: SearchNode;
  props: Props;
}

function TreeEntry({ node, props }: EntryProps) {
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState("");
  const actionTrigger = useRef<HTMLButtonElement>(null);
  const label = searchNodeLabel(node);
  const children = props.state.nodes.filter((child) => child.parentId === node.id);
  const finishEditing = () => { setEditing(false); if (props.compact) actionTrigger.current?.focus({ preventScroll: true }); };
  const saveTitle = () => { if (title.trim()) { props.onUpdate(node.id, { title: title.trim() }); finishEditing(); } };
  const mode = ({ keyword: "关键词", semantic: "语义", hybrid: "混合", audio: "以声搜声" } as Record<string, string>)[node.options.mode] ?? node.options.mode;
  const badge = ({ keyword: "词", semantic: "AI", hybrid: "AI", audio: "声" } as Record<string, string>)[node.options.mode] ?? mode;
  const saved = node.persistence === "saved";
  const status = ({ temporary: "临时", saving: "保存中", failed: "保存失败，可重试", retryable: "等待重试", saved: "已保存" } as const)[node.persistence ?? "temporary"];
  const deleteButton = <button type="button" className="quiet-button history-menu-danger" data-history-action="delete" aria-label={`删除搜索分支 ${label}`} title={node.deleting ? "删除中…" : "删除搜索记录，不删除源音频"} disabled={props.deleteDisabled || node.deleting || props.state.status === "loading" || props.state.status === "failed"} onClick={() => { void props.onDelete(node.id); }}>{node.deleting ? "删除中…" : "删除记录"}</button>;
  const editor = <span className="search-tree-editor"><input autoFocus={props.compact} aria-label={`搜索节点名称 ${label}`} maxLength={120} value={title} onChange={(event) => setTitle(event.target.value)} onKeyDown={(event) => { if (event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) return; if (event.key === "Enter") { event.preventDefault(); event.stopPropagation(); saveTitle(); } if (event.key === "Escape") { event.stopPropagation(); finishEditing(); } }} /><button type="button" className="quiet-button" onClick={saveTitle}>确认名称</button><button type="button" className="quiet-button" onClick={finishEditing}>取消改名</button></span>;
  const actions = <>
    {props.onActivate ? <button type="button" className="quiet-button" data-history-action="restore" aria-label={`恢复搜索 ${label}`} aria-current={props.activeId === node.id ? "page" : undefined} title="恢复：校验完整保存结果和素材身份，不重新推理" disabled={node.deleting} onClick={() => props.onRestore(node)}>校验恢复</button> : null}
    <button type="button" className="quiet-button" data-history-action="refresh" aria-label={props.activeId === node.id ? "重新执行当前搜索" : `重新执行搜索 ${label}`} title="重查：显式重查原条件；子节点仍限制在原父快照" disabled={props.searching || node.deleting} onClick={() => props.onRefresh(node)}>{props.compact ? "重新搜索" : "↻"}</button>
    <button type="button" className="quiet-button" data-history-action="rename" aria-label={`重命名搜索 ${label}`} title="重命名搜索" disabled={node.deleting} onClick={() => { if (!editing) { setTitle(label); setEditing(true); } }}>重命名</button>
    {props.onOpenColumn ? <button type="button" className="quiet-button" data-history-action="column" aria-label={`新栏打开搜索 ${label}`} title="新栏打开搜索" disabled={node.deleting} onClick={() => props.onOpenColumn?.(node)}>新栏打开</button> : null}
    {deleteButton}
  </>;
  const cursors = props.columnCursors?.filter((cursor) => cursor.nodeId === node.id).map((cursor) => <small key={cursor.id} className={cursor.focused ? "search-tree-cursor search-tree-cursor--focused" : "search-tree-cursor"} aria-label={`结果栏游标 ${cursor.name}${cursor.focused ? " 当前" : ""}`} title={`${cursor.name}${cursor.focused ? " 当前" : ""}`}>{props.compact ? "●" : cursor.name}</small>);
  const persistence = <>
    {!props.compact ? cursors : null}
    <small role="status" aria-label={`搜索节点保存状态 ${label}`}>{status}</small>
    {node.persistence === "failed" || node.persistence === "retryable" ? <button type="button" className="quiet-button" aria-label={`重试保存搜索 ${label}`} onClick={() => props.onRetry(node.id)}>重试保存</button> : null}
  </>;
  const titleControl = <button type="button" className="quiet-button search-tree-title" aria-label={`${props.onActivate ? "切换搜索" : "恢复搜索"} ${label}`} aria-current={props.activeId === node.id ? "page" : undefined} title={`${label} · ${node.total.toLocaleString()} 条 · ${mode} · ${status}`} disabled={node.deleting} onClick={() => (props.onActivate ?? props.onRestore)(node)}>{label}</button>;
  return <li role="treeitem" data-node-id={node.id} data-persistence={node.persistence ?? "temporary"} data-editing={editing} aria-label={`搜索节点 ${label}`} aria-expanded={children.length ? !node.collapsed : undefined} aria-selected={props.activeId === node.id}>
    <div className={`persistent-search-tree__row${props.selectedIds ? " persistent-search-tree__row--selecting" : ""}`}>
      {props.selectedIds ? <input type="checkbox" aria-label={`选择搜索记录 ${label}`} checked={props.selectedIds.has(node.id)} disabled={props.deleteDisabled || node.deleting} onChange={() => props.onSelect?.(node.id)} /> : null}
      {children.length ? <button type="button" className="quiet-button search-tree-branch" aria-label={`${node.collapsed ? "展开" : "折叠"}搜索分支 ${label}`} disabled={node.deleting} onClick={() => props.onUpdate(node.id, { collapsed: !node.collapsed })}>{node.collapsed ? "▸" : "▾"}</button> : props.compact ? <span aria-hidden="true" /> : null}
      {props.compact ? <>
        <small className="search-tree-sr-only" aria-label={`搜索模式 ${label}`} title={mode}>{badge}</small>
        <div className="search-tree-body">
          {titleControl}
          {cursors?.length ? <span className="search-tree-cursors">{cursors}</span> : null}
          {saved ? <small className="search-tree-sr-only" role="status" aria-label={`搜索节点保存状态 ${label}`} title={status}>{status}</small> : null}
        </div>
        <HistoryActionMenu label={`显示记录操作 ${label}`} groupLabel={`搜索操作 ${label}`} triggerRef={actionTrigger} disabled={node.deleting}>{actions}</HistoryActionMenu>
        <small className="search-tree-sr-only" aria-label={`搜索结果数量 ${label}`} title={`${node.total.toLocaleString()} 条`}>{node.total.toLocaleString()}</small>
      </> : <>{editing ? editor : titleControl}{actions}{persistence}</>}
    </div>
    {props.compact ? <>
      {!saved || node.deleting ? <div className={status === "临时" && !node.deleting ? "search-tree-meta search-tree-sr-only" : "search-tree-meta"}>{!saved ? persistence : null}{node.deleting ? <small role="status">删除中…</small> : null}</div> : null}
      {editing ? editor : null}
    </> : null}
    {node.persistenceError ? <p className="error-banner" role="alert">{node.persistenceError}</p> : null}
    {children.length && !node.collapsed ? <ul role="group">{children.map((child) => <TreeEntry key={child.id} node={child} props={props} />)}</ul> : null}
  </li>;
}

export default function SearchTree(props: Props) {
  const ids = new Set(props.state.nodes.map((node) => node.id));
  const roots = props.state.nodes.filter((node) => !node.parentId || !ids.has(node.parentId));
  return <nav className={`persistent-search-tree${props.compact ? " persistent-search-tree--compact" : ""}`} aria-label="本次搜索节点">
    {props.state.status === "loading" ? <p role="status">正在加载已保存搜索树…</p> : null}
    {props.state.error ? <p className="error-banner" role="status" aria-label="搜索树存储状态">{props.state.error}</p> : null}
    {props.state.status === "failed" ? <button type="button" className="quiet-button" onClick={props.onReload}>重试加载搜索树</button> : null}
    {props.compact && !roots.length && props.state.status !== "loading" && props.state.status !== "failed" ? <p className="search-history__empty">暂无搜索记录</p> : null}
    <ul role="tree" aria-label="搜索树">{roots.map((node) => <TreeEntry key={node.id} node={node} props={props} />)}</ul>
  </nav>;
}

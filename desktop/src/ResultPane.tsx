import { memo, useLayoutEffect, useRef, useState } from "react";
import type { AudioFileRecord } from "./contracts";
import type { ResultView, ResultRuntime } from "./app-result-columns";
import type { DesktopApi } from "./lib/backend";
import { fileCategoryLabel } from "./category-language";
import WaveformThumbnail from "./WaveformThumbnail";
import SearchExecutionStatus from "./SearchExecutionStatus";

interface Props {
  api?: DesktopApi;
  categoryNames?: ReadonlyMap<string, string>;
  name: string;
  focused: boolean;
  pinned: boolean;
  collapsed: boolean;
  view: ResultView;
  runtime: ResultRuntime;
  hasLibraries: boolean;
  supportsSoundSeekerImport?: boolean;
  canCheck: boolean;
  canDrag: boolean;
  durable: boolean;
  onFocus: () => void;
  onConfigure: (patch: { name?: string; pinned?: boolean; collapsed?: boolean }) => void;
  onClose: () => void;
  onSelect: (item: AudioFileRecord) => void;
  onCheck: (id: number, range?: number[]) => void;
  onPage: (offset: number) => void;
  onScroll: (scrollTop: number) => void;
  onTransfer: (ids: number[]) => void;
}

function formatDuration(duration?: number | null) {
  if (duration == null || !Number.isFinite(duration) || duration < 0) return "—";
  const seconds = Math.floor(duration / 1000);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

export default memo(function ResultPane(props: Props) {
  const { name, view, runtime } = props;
  const { results, selected, checked, searchInfo, pageOffset } = view;
  const [editing, setEditing] = useState(false);
  const [draftName, setDraftName] = useState("");
  const selectionAnchor = useRef<number | null>(null);
  const rowGesture = useRef<{ startX: number; startY: number; moved: boolean } | null>(null);
  useLayoutEffect(() => { setEditing(false); setDraftName(""); }, [runtime]);
  useLayoutEffect(() => { selectionAnchor.current = null; rowGesture.current = null; }, [runtime, results]);
  useLayoutEffect(() => {
    if (runtime.resultTable.current) runtime.resultTable.current.scrollTop = view.scrollTop;
  }, [runtime, props.collapsed, view.pageOffset]);
  const rename = () => { if (draftName.trim()) { props.onConfigure({ name: draftName.trim() }); setEditing(false); } };
  const emptyTitle = view.isSearching ? "正在检索…" : view.error ? "检索未完成" : !props.hasLibraries ? "建立你的本地音效索引" : searchInfo ? "没有匹配的素材" : "准备浏览素材库";
  const emptyHint = view.isSearching ? "结果返回后会自动显示，无需重复点击搜索。" : view.error ? "请查看错误提示，确认后重新搜索；不会把失败当作 0 条结果。" : !props.hasLibraries ? props.supportsSoundSeekerImport ? "添加素材目录，或导入已完成的 SoundSeeker 索引。" : "添加素材目录，建立本地音效索引。" : searchInfo ? "试试更短的声音描述，或检查搜索范围与筛选条件。" : "可在上方输入描述搜索，或在左侧选择分类浏览。";
  return <section role="group" aria-label={`结果栏 ${name}`} className={`result-pane${props.focused ? " result-pane--focused" : ""}${props.collapsed ? " result-pane--collapsed" : ""}`} onPointerDown={(event) => { if ((event.target as HTMLElement).closest(".result-table")) props.onFocus(); }}>
    <header className="result-pane__toolbar">
      <button type="button" className="quiet-button result-pane__title" aria-label={`聚焦结果栏 ${name}`} aria-pressed={props.focused} onClick={props.onFocus}>{name}{view.isSearching ? " · 检索中…" : ""}</button>
      {!props.collapsed ? <div className="result-pane__feedback"><div><span className="result-pane__count">{searchInfo ? `共 ${searchInfo.total.toLocaleString()} 条 · 当前 ${results.length ? pageOffset + 1 : 0}–${pageOffset + results.length} · ${searchInfo.elapsedMs} ms` : view.isSearching ? "正在读取素材…" : view.error ? "素材读取未完成" : `${results.length} 个素材`}</span>
        <span className="result-pane__pending" role="status" aria-label={`结果加载状态 ${name}`} title="新的搜索返回前，保留当前结果、选择和试听">{view.isSearching ? results.length > 0 ? searchInfo ? "正在检索，当前仍显示上次结果" : "已显示首批素材，正在准备完整结果" : "正在检索…" : ""}</span>
      </div>{searchInfo ? <details className="result-pane__help" onKeyDown={(event) => {
        if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); event.currentTarget.open = false; event.currentTarget.querySelector("summary")?.focus(); }
      }}><summary>结果说明</summary><div><p>翻页保持本次结果与顺序；修改条件后点搜索生效。{props.durable ? "已保存结果按持久节点恢复；重查请显式点击 ↻。" : "未保存快照最多保留 15 分钟；保存失败请及时重试。"}</p><p>单击试听 · ↑↓ 切换音效 · 空格播放 / 暂停 · 直接拖动到 DAW</p></div></details> : null}</div> : null}
      <button type="button" className="quiet-button" aria-label={`固定结果栏 ${name}`} aria-pressed={props.pinned} onClick={() => props.onConfigure({ pinned: !props.pinned })}>{props.pinned ? "已固定" : "固定"}</button>
      <button type="button" className="quiet-button" aria-label={`${props.collapsed ? "展开" : "收起"}结果栏 ${name}`} onClick={() => props.onConfigure({ collapsed: !props.collapsed })}>{props.collapsed ? "展开" : "收起"}</button>
      <button type="button" className="quiet-button" aria-label={`重命名结果栏 ${name}`} onClick={() => { setDraftName(name); setEditing(true); }}>改名</button>
      <button type="button" className="quiet-button" aria-label={`关闭结果栏 ${name}`} disabled={props.pinned} onClick={props.onClose}>×</button>
    </header>
    {editing ? <div className="result-pane__rename"><input autoFocus aria-label={`结果栏名称 ${name}`} maxLength={120} value={draftName} onChange={(event) => setDraftName(event.target.value)} onKeyDown={(event) => {
      if (event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) return;
      if (event.key === "Enter" || event.key === "Escape") { event.preventDefault(); event.stopPropagation(); }
      if (event.key === "Enter") rename();
      if (event.key === "Escape") setEditing(false);
    }} /><button type="button" onClick={rename}>确认栏名</button><button type="button" onClick={() => setEditing(false)}>取消栏名</button></div> : null}
    {!props.collapsed ? <>
      <SearchExecutionStatus approximate={searchInfo?.approximate} execution={searchInfo?.searchExecution} />
      {view.error && !props.focused ? <p className="error-banner" role="alert">{view.error}</p> : null}
      {!results.length ? <div className="empty-state" aria-label={`结果内容 ${name}`} aria-busy={view.isSearching}><div className="empty-state__icon" aria-hidden="true">≈</div><h3>{emptyTitle}</h3><p>{emptyHint}</p></div> :
        <div className="result-table" role="list" aria-label={`结果内容 ${name}`} aria-busy={view.isSearching} ref={runtime.resultTable} onScroll={(event) => props.onScroll(event.currentTarget.scrollTop)}>
          <div className="result-table__header" aria-hidden="true"><span>波形</span><span>名称</span><span>分类</span><span>时长</span><span>匹配</span><span>采样率</span><span>声道</span></div>
          {results.map((item, itemIndex) => <div role="listitem" key={item.id} className="selectable-row">
            {props.canCheck ? <input type="checkbox" aria-label={`勾选 ${item.fileName}`} checked={checked.has(item.id)} onChange={() => { selectionAnchor.current = item.id; props.onCheck(item.id); }} /> : null}
            <button type="button" aria-label={`选择 ${item.fileName}`} aria-pressed={selected?.id === item.id} className={selected?.id === item.id ? "result-row result-row--selected" : "result-row"}
              onKeyDown={(event) => {
                if (event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229 || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
                if (event.key === "Enter") { rowGesture.current = null; return; }
                if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) return;
                event.preventDefault(); event.stopPropagation();
                rowGesture.current = null;
                const targetIndex = event.key === "Home" ? 0 : event.key === "End" ? results.length - 1 : Math.max(0, Math.min(results.length - 1, itemIndex + (event.key === "ArrowDown" ? 1 : -1)));
                if (targetIndex === itemIndex) return;
                const target = results[targetIndex];
                selectionAnchor.current = target.id;
                const row = runtime.resultTable.current?.querySelectorAll<HTMLButtonElement>("button.result-row")[targetIndex];
                row?.focus({ preventScroll: true });
                row?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
                props.onSelect(target);
              }}
              onPointerDown={(event) => { rowGesture.current = { startX: event.clientX, startY: event.clientY, moved: event.button !== 0 }; }}
              onPointerMove={(event) => { const gesture = rowGesture.current; if (gesture && Math.hypot(event.clientX - gesture.startX, event.clientY - gesture.startY) >= 4) gesture.moved = true; }}
              onPointerCancel={() => { if (rowGesture.current) rowGesture.current.moved = true; }}
              onClick={(event) => {
                const moved = rowGesture.current?.moved;
                rowGesture.current = null;
                if (moved || event.altKey) return;
                if (event.ctrlKey || event.metaKey || event.shiftKey) {
                  if (!props.canCheck) return;
                  const anchor = results.findIndex((entry) => entry.id === (selectionAnchor.current ?? selected?.id));
                  const target = results.findIndex((entry) => entry.id === item.id);
                  props.onCheck(item.id, event.shiftKey ? results.slice(anchor < 0 ? target : Math.min(anchor, target), Math.max(anchor, target) + 1).map((entry) => entry.id) : undefined);
                  if (!event.shiftKey) selectionAnchor.current = item.id;
                  return;
                }
                selectionAnchor.current = item.id;
                props.onSelect(item);
              }} draggable={props.canDrag} onDragStart={(event) => { event.preventDefault(); rowGesture.current = { startX: event.clientX, startY: event.clientY, moved: true }; props.onTransfer(checked.has(item.id) ? [...checked] : [item.id]); }}>
              {props.api ? <WaveformThumbnail api={props.api} file={item} root={runtime.resultTable} /> : <span className="result-waveform" title="波形服务未连接">—</span>}
              <span className="result-row__name"><strong title={[item.fileName, item.description, item.path].filter(Boolean).join("\n")}>{item.fileName}</strong></span>
              <span className="result-row__category" title={`${item.ucsCatid || ""} ${fileCategoryLabel(item, props.categoryNames)}`.trim()}>{fileCategoryLabel(item, props.categoryNames)}</span>
              <span title={item.durationMs == null ? "未知时长" : `${(item.durationMs / 1000).toFixed(3)} 秒`}>{formatDuration(item.durationMs)}</span>
              <span className="result-match" data-ranked={Number.isFinite(item.semanticScore) || undefined} title="CLAP 余弦相似度，不是概率；仅关键词结果不显示语义分数">{item.semanticScore != null && Number.isFinite(item.semanticScore) ? item.semanticScore.toFixed(2) : "—"}</span>
              <span title={item.sampleRate ? `${item.sampleRate} Hz` : "未知采样率"}>{item.sampleRate ? `${Number((item.sampleRate / 1000).toFixed(2))}k` : "—"}</span>
              <span title={item.channels ? `${item.channels} 声道` : "未知声道"}>{item.channels === 1 ? "单声道" : item.channels === 2 ? "立体声" : item.channels ? `${item.channels} ch` : "—"}</span>
            </button>
          </div>)}
          <div className="pagination">
            {pageOffset > 0 ? <button type="button" className="quiet-button" disabled={view.isSearching} onClick={() => props.onPage(Math.max(0, pageOffset - 200))}>上一页</button> : null}
            {searchInfo?.hasMore ? <button type="button" className="quiet-button" disabled={view.isSearching} onClick={() => props.onPage(pageOffset + 200)}>下一页</button> : null}
          </div>
        </div>}
    </> : null}
  </section>;
});

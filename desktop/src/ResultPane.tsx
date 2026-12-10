import { memo, useCallback, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import type { AudioFileRecord } from "./contracts";
import type { ResultView, ResultRuntime } from "./app-result-columns";
import type { DesktopApi } from "./lib/backend";
import { fileCategoryLabel } from "./category-language";
import WaveformThumbnail from "./WaveformThumbnail";
import { PackageThumbnail } from "./PackageCover";
import SearchExecutionStatus from "./SearchExecutionStatus";
import { RESULT_BATCH_SIZE, RESULT_ROW_HEIGHT } from "./result-scroll";
import { isScopedSimilaritySort } from "./search-model";
import { useVariantPages } from "./use-variant-pages";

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
  onLoadMore?: (offset: number) => void;
  onExpandLimit?: () => void;
  onScroll: (scrollTop: number) => void;
  onTransfer: (ids: number[]) => void;
  onReorderSimilarity?: () => void;
}

function formatDuration(duration?: number | null) {
  if (duration == null || !Number.isFinite(duration) || duration < 0) return "—";
  const seconds = Math.floor(duration / 1000);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

const resultRowSize = () => RESULT_ROW_HEIGHT;

export default memo(function ResultPane(props: Props) {
  const { name, view, runtime } = props;
  const { selected, checked, searchInfo } = view;
  const scopedSimilarity = isScopedSimilaritySort(view.sort) && Boolean(view.searchReferenceId);
  const reference = scopedSimilarity && view.similarityReference?.id === view.searchReferenceId ? view.similarityReference : null;
  const durable = Boolean(props.durable && view.nodeId);
  const token = durable ? view.nodeId ?? undefined : searchInfo?.sessionId;
  const [fold, setFold] = useState(false);
  const canFold = Boolean(scopedSimilarity && token && props.api?.request && searchInfo);
  const grouped = canFold && fold;
  const projection = grouped && !props.collapsed && !view.isSearching ? token : undefined;
  const groups = useVariantPages(props.api, projection, durable, searchInfo?.total ?? 0);
  const [openGroup, setOpenGroup] = useState<{ token: string; id: number } | null>(null);
  const groupId = projection && openGroup?.token === projection ? openGroup.id : undefined;
  const members = useVariantPages(props.api, groupId !== undefined ? projection : undefined, durable, searchInfo?.total ?? 0, groupId);
  const entries = useMemo(() => groups.entries.flatMap(row => row.file.id === groupId ? [row, ...members.entries] : [row]), [groups.entries, members.entries, groupId]);
  const childIds = useMemo(() => new Set(members.entries.map(row => row.file.id)), [members.entries]);
  const results = useMemo(() => grouped ? entries.map(row => row.file) : view.results, [grouped, entries, view.results]);
  const pageOffset = grouped ? 0 : view.pageOffset;
  const beforeLimit = searchInfo?.retrieval?.matchedBeforeLimit;
  const limited = searchInfo && searchInfo.retrieval?.resultLimit !== undefined && beforeLimit !== undefined && beforeLimit > searchInfo.total;
  const [editing, setEditing] = useState(false);
  const [draftName, setDraftName] = useState("");
  const selectionAnchor = useRef<number | null>(null);
  const rowGesture = useRef<{ startX: number; startY: number; moved: boolean } | null>(null);
  const autoRequested = useRef("");
  const pendingFocus = useRef<number | null>(null);
  const headerHeight = 26;
  const resultKey = useCallback((index: number) => results[index].id, [results]);
  const virtualizer = useVirtualizer({
    count: results.length,
    getScrollElement: () => runtime.resultTable.current,
    estimateSize: resultRowSize,
    getItemKey: resultKey,
    enabled: !props.collapsed && results.length > RESULT_BATCH_SIZE,
    initialOffset: () => runtime.resultTable.current?.scrollTop ?? view.scrollTop,
    scrollMargin: headerHeight,
    overscan: 10,
  });
  const virtualRows = virtualizer.getVirtualItems();
  const windowed = results.length > RESULT_BATCH_SIZE && Boolean(virtualizer.scrollRect?.height) && virtualRows.length > 0;
  const firstRendered = windowed ? virtualRows[0].index : 0;
  const pastRendered = windowed ? virtualRows.at(-1)!.index + 1 : results.length;
  const nextOffset = pageOffset + results.length;
  const loadKey = `${view.nodeId ?? searchInfo?.sessionId ?? ""}:${nextOffset}`;
  const loadingNext = view.isSearching && runtime.loadingMore.current;
  const maybeLoadMore = () => {
    if (grouped) { if (props.focused) groups.next(); return; }
    if (!props.focused || !props.onLoadMore || view.isSearching || view.error || !searchInfo?.hasMore || autoRequested.current === loadKey) return;
    autoRequested.current = loadKey;
    props.onLoadMore(nextOffset);
  };
  const findRow = (index: number) => runtime.resultTable.current?.querySelector<HTMLButtonElement>(`button[data-result-index="${index}"]`);
  useLayoutEffect(() => { setEditing(false); setDraftName(""); }, [runtime]);
  useLayoutEffect(() => { autoRequested.current = ""; }, [runtime, searchInfo]);
  useLayoutEffect(() => { selectionAnchor.current = null; rowGesture.current = null; pendingFocus.current = null; }, [runtime, view.nodeId, pageOffset, results[0]?.id]);
  useLayoutEffect(() => {
    if (runtime.resultTable.current) runtime.resultTable.current.scrollTop = grouped ? 0 : view.scrollTop;
  }, [runtime, props.collapsed, view.pageOffset, grouped]);
  useLayoutEffect(() => {
    if (pendingFocus.current === null) return;
    const row = findRow(pendingFocus.current);
    if (row) { row.focus({ preventScroll: true }); pendingFocus.current = null; }
  }, [firstRendered, pastRendered]);
  const rename = () => { if (draftName.trim()) { props.onConfigure({ name: draftName.trim() }); setEditing(false); } };
  const waitingWithoutRows = view.isSearching && !results.length;
  const emptyTitle = view.isSearching ? "正在检索…" : view.error ? "检索未完成" : scopedSimilarity ? searchInfo?.retrieval?.reason === "semantic_unavailable" ? "相似检索不可用" : "范围内没有可用的相似结果" : !props.hasLibraries ? "建立你的本地音效索引" : searchInfo ? "没有匹配的素材" : "准备浏览素材库";
  const emptyHint = scopedSimilarity || view.isSearching || view.error ? "" : !props.hasLibraries ? props.supportsSoundSeekerImport ? "添加素材目录，或导入 SoundSeeker 索引。" : "添加素材目录，建立本地音效索引。" : searchInfo ? "试试放宽筛选条件。" : "";
  return <section role="group" aria-label={`结果栏 ${name}`} className={`result-pane${props.focused ? " result-pane--focused" : ""}${props.collapsed ? " result-pane--collapsed" : ""}`} onPointerDown={(event) => { if ((event.target as HTMLElement).closest(".result-table")) props.onFocus(); }}>
    <header className="result-pane__toolbar">
      <button type="button" className="quiet-button result-pane__title" aria-label={`聚焦结果栏 ${name}`} aria-pressed={props.focused} onClick={props.onFocus}>{name}{props.collapsed && view.isSearching ? loadingNext ? " · 加载中…" : " · 检索中…" : ""}</button>
      {!props.collapsed ? <div className="result-pane__feedback"><div><span className="result-pane__count">{grouped && searchInfo ? `${groups.total === undefined || groups.error ? "" : groups.total.toLocaleString() + " 组 · "}${searchInfo.total.toLocaleString()} 条` : waitingWithoutRows ? "" : searchInfo ? `${limited ? "前" : searchInfo.totalIsExact ? "共" : "候选"} ${searchInfo.total.toLocaleString()} 条${pageOffset > 0 || searchInfo.hasMore ? ` · ${results.length ? pageOffset + 1 : 0}–${pageOffset + results.length}` : ""}` : view.error ? "素材读取未完成" : `${results.length} 个素材`}</span>
        <span className={waitingWithoutRows ? "result-pane__pending workbench-visually-hidden" : "result-pane__pending"} role="status" aria-label={`结果加载状态 ${name}`} title="新的搜索返回前，保留当前结果、选择和试听">{loadingNext ? "加载更多…" : view.isSearching ? results.length > 0 ? searchInfo ? "正在检索，当前仍显示上次结果" : "已显示首批素材，正在准备完整结果" : "正在检索…" : ""}</span>
      </div>{searchInfo ? <details className="result-pane__help" onKeyDown={(event) => {
        if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); event.currentTarget.open = false; event.currentTarget.querySelector("summary")?.focus(); }
      }}><summary>结果说明</summary><div>
        {searchInfo.translatedQuery ? <p>本地译文：{searchInfo.translatedQuery}</p> : null}
        <p>检索耗时：{searchInfo.elapsedMs.toLocaleString()} ms</p>
        <p>连续加载和手动翻页保持本次结果与顺序。{props.durable ? "已保存结果可恢复；重查请显式点击 ↻。" : "未保存结果可能在缓存淘汰或后台重启后失效。"}</p>
        <p>单击试听 · ↑↓ 切换音效 · 空格播放 / 暂停 · 直接拖动到 DAW</p>
      </div></details> : null}</div> : null}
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
      {limited ? <div className="result-limit">
        <span role="status" aria-label="结果条数限制">{searchInfo.totalIsExact ? "筛选通过" : "本次候选通过筛选"} {beforeLimit.toLocaleString()} 条 · 仅返回前 {searchInfo.total.toLocaleString()} 条</span>
        {view.lastSearch?.retrievalPolicy?.mode === "focused" && searchInfo.totalIsExact && props.onExpandLimit ? <button type="button" className="quiet-button" disabled={view.isSearching} onClick={props.onExpandLimit}>查看全部筛选结果</button> : null}
      </div> : null}
      {view.error && !props.focused ? <p className="error-banner" role="alert">{view.error}</p> : null}
      {scopedSimilarity ? <div className="similarity-reference">
        <span className="similarity-reference__badge">参考</span>
        {reference ? <button className="quiet-button similarity-reference__file" type="button" aria-label={`试听参考 ${reference.fileName}`} aria-pressed={selected?.id === reference.id} title={reference.fileName}
          draggable={props.canDrag} onDragStart={(event) => { event.preventDefault(); props.onTransfer([reference.id]); }}
          onClick={() => props.onSelect(reference)}>{reference.fileName}</button> :
          <span className="similarity-reference__file">{view.isSearching ? "正在读取参考…" : "参考素材不可用"}</span>}
        {canFold ? <button type="button" className="quiet-button variant-toggle" aria-pressed={grouped} disabled={view.isSearching}
          onClick={() => { setFold(!fold); setOpenGroup(null); }}>折叠同源变体</button> : null}
        {props.onReorderSimilarity ? <button type="button" className="quiet-button" aria-label={view.sort === "similarity-asc" ? "相似度降序" : "相似度升序"}
          title={view.sort === "similarity-asc" ? "改为相似度降序" : "改为相似度升序"} disabled={!searchInfo || view.isSearching}
          onClick={props.onReorderSimilarity}>相似度 {view.sort === "similarity-asc" ? "↑" : "↓"}</button> : null}
      </div> : null}
      {grouped && (groups.error || members.error) ? <div role="alert" className="error-banner">{groups.error || members.error} <button type="button" onClick={groups.error ? groups.retry : members.retry}>重试</button></div> : null}
      {grouped && groupId !== undefined && (members.pending || members.more) ? <div className="pagination">{members.pending ? <span role="status">正在读取同组版本…</span> : <button type="button" className="quiet-button" onClick={members.next}>更多同组版本</button>}</div> : null}
      {!results.length ? <div className="empty-state" aria-label={`结果内容 ${name}`} aria-busy={view.isSearching || groups.pending}><div className="empty-state__icon" aria-hidden="true">≈</div><h3>{grouped && groups.error ? "分组未完成" : groups.pending ? "正在整理同源变体…" : emptyTitle}</h3>{emptyHint ? <p>{emptyHint}</p> : null}</div> :
        <div className={`result-table${grouped ? " result-table--variants" : ""}${props.canCheck ? " result-table--selectable" : ""}`} role="list" aria-label={`结果内容 ${name}`} aria-busy={view.isSearching || groups.pending} ref={runtime.resultTable} onScroll={(event) => {
          const { scrollTop, scrollHeight, clientHeight } = event.currentTarget;
          if (!grouped) props.onScroll(scrollTop);
          if (clientHeight > 0 && scrollTop > 0 && scrollHeight - scrollTop - clientHeight <= 12 * RESULT_ROW_HEIGHT) maybeLoadMore();
        }}>
          <div className="result-table__header" aria-hidden="true"><span className="result-match">{scopedSimilarity ? "相似度" : "匹配"}</span><span>封面</span><span>名称</span><span className="result-stat">时长</span><span className="result-stat result-rate">采样率</span><span className="result-stat result-channel">声道</span><span className="result-row__category">分类</span></div>
          {windowed && firstRendered > 0 ? <div aria-hidden="true" style={{ height: firstRendered * RESULT_ROW_HEIGHT }} /> : null}
          {results.slice(firstRendered, pastRendered).map((item, index) => {
            const itemIndex = firstRendered + index;
            const count = grouped ? entries[itemIndex].variantCount : 0;
            return <div role="listitem" key={item.id} aria-posinset={pageOffset + itemIndex + 1} aria-setsize={grouped ? (groups.more || members.more ? -1 : results.length) : searchInfo?.total ?? results.length} className="selectable-row">
            {props.canCheck ? <input type="checkbox" aria-label={`勾选 ${item.fileName}`} checked={checked.has(item.id)} onChange={() => { selectionAnchor.current = item.id; props.onCheck(item.id); }} /> : null}
            {grouped ? <span className={childIds.has(item.id) ? "variant-slot variant-slot--child" : "variant-slot"}>{count > 1 ? <button type="button" className="quiet-button variant-disclosure" aria-expanded={groupId === item.id}
              aria-label={`${groupId === item.id ? "收起" : "展开"} ${item.fileName} 的 ${count} 个版本`} title={`${count} 个同源版本`}
              onClick={() => setOpenGroup(groupId === item.id || !token ? null : { token, id: item.id })}>
              <span aria-hidden="true">{groupId === item.id ? "▾" : "▸"}</span>{count}</button> : null}</span> : null}
            <button type="button" data-result-index={itemIndex} aria-label={`选择 ${item.fileName}`} aria-pressed={selected?.id === item.id} className={selected?.id === item.id ? "result-row result-row--selected" : "result-row"}
              onKeyDown={(event) => {
                if (event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229 || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
                if (event.key === "Enter") { rowGesture.current = null; return; }
                if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) return;
                event.preventDefault(); event.stopPropagation();
                rowGesture.current = null;
                const targetIndex = event.key === "Home" ? 0 : event.key === "End" ? results.length - 1 : Math.max(0, Math.min(results.length - 1, itemIndex + (event.key === "ArrowDown" ? 1 : -1)));
                if (targetIndex === itemIndex) {
                  if (event.key === "ArrowDown" && itemIndex === results.length - 1) maybeLoadMore();
                  return;
                }
                const target = results[targetIndex];
                selectionAnchor.current = target.id;
                const row = findRow(targetIndex);
                if (row) {
                  row.focus({ preventScroll: true });
                  row.scrollIntoView?.({ block: "nearest", inline: "nearest" });
                } else if (windowed) {
                  pendingFocus.current = targetIndex;
                  virtualizer.scrollToIndex(targetIndex, { align: "auto" });
                }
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
              <span className="result-match" data-ranked={Number.isFinite(item.semanticScore) || undefined} title="CLAP 余弦相似度，不是概率；仅关键词结果不显示语义分数">{item.semanticScore != null && Number.isFinite(item.semanticScore) ? item.semanticScore.toFixed(2) : "—"}</span>
              <span className="result-media">
                {props.api ? <PackageThumbnail api={props.api} file={item} root={runtime.resultTable} /> : <span className="package-thumbnail" aria-hidden="true" />}
                {props.api ? <WaveformThumbnail api={props.api} file={item} root={runtime.resultTable} /> : <span className="result-waveform" title="波形服务未连接">—</span>}
              </span>
              <span className="result-row__name"><strong title={[item.fileName, item.description, item.path].filter(Boolean).join("\n")}>{item.fileName}</strong></span>
              <span className="result-stat" title={item.durationMs == null ? "未知时长" : `${(item.durationMs / 1000).toFixed(3)} 秒`}>{formatDuration(item.durationMs)}</span>
              <span className="result-stat result-rate" title={item.sampleRate ? `${item.sampleRate} Hz` : "未知采样率"}>{item.sampleRate ? `${Number((item.sampleRate / 1000).toFixed(2))}k` : "—"}</span>
              <span className="result-stat result-channel" title={item.channels ? `${item.channels} 声道` : "未知声道"}>{item.channels === 1 ? "单声道" : item.channels === 2 ? "立体声" : item.channels ? `${item.channels} ch` : "—"}</span>
              <span className="result-row__category" title={`${item.ucsCatid || ""} ${fileCategoryLabel(item, props.categoryNames)}`.trim()}>{fileCategoryLabel(item, props.categoryNames)}</span>
            </button>
          </div>;
          })}
          {windowed && pastRendered < results.length ? <div aria-hidden="true" style={{ height: (results.length - pastRendered) * RESULT_ROW_HEIGHT }} /> : null}
          <div className="pagination">
            {pageOffset > 0 ? <button type="button" className="quiet-button" disabled={view.isSearching} onClick={() => props.onPage(Math.max(0, pageOffset - RESULT_BATCH_SIZE))}>上一页</button> : null}
            {grouped ? groups.more ? <button type="button" className="quiet-button" disabled={groups.pending || !!groups.error} onClick={groups.next}>更多分组</button> : null : searchInfo?.hasMore ? <button type="button" className="quiet-button" disabled={view.isSearching} onClick={() => props.onPage(pageOffset + Math.max(RESULT_BATCH_SIZE, results.length))}>下一页</button> : null}
          </div>
        </div>}
    </> : null}
  </section>;
});

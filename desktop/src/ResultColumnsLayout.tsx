import { useId, useLayoutEffect, useRef, useState } from "react";
import type { DragEvent, MouseEvent as ReactMouseEvent, PointerEvent as ReactPointerEvent, ReactNode } from "react";
import { createPortal } from "react-dom";
import {
  equalizeResultColumnPair,
  reconcileResultColumnLayout,
  resizeResultColumnPair,
  resultColumnWeight,
  type ResultColumnDescriptor,
  type ResultColumnWeights,
} from "./result-column-layout";
import "./styles/result-columns.css";

export interface ResultColumnsLayoutProps {
  columns: readonly ResultColumnDescriptor[];
  focusedId: string | null;
  onFocus: (id: string) => void;
  onReorder: (sourceId: string, targetId: string, before: boolean) => void;
  renderColumn: (id: string) => ReactNode;
  navigationHost?: HTMLElement | null;
  tabsOnly?: boolean;
  onNewTab?: () => void;
  onCloseTab?: (id: string) => void;
  onRenameTab?: (id: string, name: string) => void;
}

export default function ResultColumnsLayout({ columns, focusedId, onFocus, onReorder, renderColumn, navigationHost, tabsOnly, onNewTab, onCloseTab, onRenameTab }: ResultColumnsLayoutProps) {
  const instanceId = useId();
  const wrapperRef = useRef<HTMLDivElement>(null);
  const paneRefs = useRef(new Map<string, HTMLDivElement>());
  const separatorRefs = useRef(new Map<string, HTMLDivElement>());
  const tabRefs = useRef(new Map<string, HTMLButtonElement>());
  const dragSourceRef = useRef<string | null>(null);
  const stopResizeRef = useRef<(() => void) | null>(null);
  const [width, setWidth] = useState(() => window.innerWidth || 0);
  const [layout, setLayout] = useState(() => reconcileResultColumnLayout({ columns, focusedId, width }));
  const [weights, setWeights] = useState<ResultColumnWeights>({});
  const [rovingId, setRovingId] = useState(focusedId);
  const [rename, setRename] = useState<{ id: string; value: string } | null>(null);
  const navRef = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    const wrapper = wrapperRef.current;
    if (!wrapper) return;
    let observedWidth: number | undefined;
    const measure = () => {
      const measuredWidth = wrapper.getBoundingClientRect().width;
      setWidth(observedWidth ?? (measuredWidth > 0 ? measuredWidth : window.innerWidth || 0));
    };
    measure();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver((entries) => {
      const entry = entries.find((candidate) => candidate.target === wrapper);
      if (!entry || !Number.isFinite(entry.contentRect.width) || entry.contentRect.width < 0) return;
      observedWidth = entry.contentRect.width;
      setWidth(observedWidth);
    });
    observer?.observe(wrapper);
    window.addEventListener("resize", measure);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, []);

  useLayoutEffect(() => {
    setLayout((previous) => reconcileResultColumnLayout({ columns, focusedId, width }, previous));
    stopResizeRef.current?.();
  }, [columns, focusedId, width]);

  useLayoutEffect(() => {
    const liveIds = new Set(columns.map((column) => column.id));
    setWeights((previous) => Object.keys(previous).some((id) => !liveIds.has(id))
      ? Object.fromEntries(Object.entries(previous).filter(([id]) => liveIds.has(id))) : previous);
    if (dragSourceRef.current !== null && !liveIds.has(dragSourceRef.current)) dragSourceRef.current = null;
  }, [columns]);

  useLayoutEffect(() => { setRovingId(focusedId); }, [focusedId]);
  useLayoutEffect(() => () => stopResizeRef.current?.(), []);

  const visibleIds = new Set(tabsOnly && focusedId !== null ? [focusedId] : layout.visibleIds);
  const visibleColumns = columns.filter((column) => visibleIds.has(column.id));
  const totalWeight = visibleColumns.reduce((total, column) => total + resultColumnWeight(weights, column.id), 0);

  useLayoutEffect(() => {
    if (!navigationHost || focusedId == null || !navRef.current) return;
    const tab = tabRefs.current.get(focusedId)?.parentElement;
    if (!tab) return;
    const viewport = navRef.current.getBoundingClientRect();
    const bounds = tab.getBoundingClientRect();
    if (bounds.right > viewport.right) navRef.current.scrollLeft += bounds.right - viewport.right;
    else if (bounds.left < viewport.left) navRef.current.scrollLeft -= viewport.left - bounds.left;
  }, [focusedId, navigationHost]);

  useLayoutEffect(() => {
    const wrapperLeft = wrapperRef.current?.getBoundingClientRect().left ?? 0;
    for (const column of visibleColumns.slice(0, -1)) {
      const pane = paneRefs.current.get(column.id);
      const separator = separatorRefs.current.get(column.id);
      if (!pane || !separator) continue;
      const bounds = pane.getBoundingClientRect();
      const headerHeight = pane.querySelector("header")?.getBoundingClientRect().height ?? 0;
      separator.style.top = `${Math.round(headerHeight > 0 ? headerHeight : 34)}px`;
      if (bounds.width > 0) separator.style.left = `${bounds.right - wrapperLeft - 3}px`;
    }
  });

  const currentRovingId = columns.some((column) => column.id === rovingId) ? rovingId
    : columns.find((column) => column.id === focusedId)?.id ?? columns[0]?.id;
  const paneId = (id: string) => `${instanceId}-pane-${encodeURIComponent(id)}`;
  const tabId = (id: string) => `${instanceId}-tab-${encodeURIComponent(id)}`;
  const pairWidths = (leftId: string, rightId: string) => {
    const leftWidth = paneRefs.current.get(leftId)?.getBoundingClientRect().width ?? 0;
    const rightWidth = paneRefs.current.get(rightId)?.getBoundingClientRect().width ?? 0;
    if (leftWidth > 0 || rightWidth > 0) return { leftWidth, rightWidth };
    const pixelsPerWeight = Math.max(0, width) / (totalWeight || 1);
    return {
      leftWidth: pixelsPerWeight * resultColumnWeight(weights, leftId),
      rightWidth: pixelsPerWeight * resultColumnWeight(weights, rightId),
    };
  };

  const startResize = (event: ReactMouseEvent | ReactPointerEvent, leftId: string, rightId: string, pointer: boolean) => {
    if (event.button !== 0 || stopResizeRef.current) return;
    if (pointer && (event as ReactPointerEvent).isPrimary === false) return;
    const { leftWidth, rightWidth } = pairWidths(leftId, rightId);
    if (leftWidth + rightWidth < 600) return;
    event.preventDefault();
    const startX = event.clientX;
    const pointerId = pointer ? (event as ReactPointerEvent).pointerId : undefined;
    const startingWeights = weights;
    const moveType = pointer ? "pointermove" : "mousemove";
    const upType = pointer ? "pointerup" : "mouseup";
    const matchingPointer = (nativeEvent: MouseEvent) => !pointer || (nativeEvent as PointerEvent).pointerId === pointerId;
    const move = (nativeEvent: MouseEvent) => {
      if (!matchingPointer(nativeEvent)) return;
      setWeights((previous) => {
        const resized = resizeResultColumnPair(startingWeights, leftId, rightId, leftWidth, rightWidth, nativeEvent.clientX - startX);
        return { ...previous, [leftId]: resultColumnWeight(resized, leftId), [rightId]: resultColumnWeight(resized, rightId) };
      });
    };
    const stop = () => {
      document.removeEventListener(moveType, move);
      document.removeEventListener(upType, finish);
      document.removeEventListener("pointercancel", finish);
      window.removeEventListener("blur", stop);
      stopResizeRef.current = null;
    };
    const finish = (nativeEvent: MouseEvent) => { if (matchingPointer(nativeEvent)) stop(); };
    stopResizeRef.current = stop;
    document.addEventListener(moveType, move);
    document.addEventListener(upType, finish);
    if (pointer) document.addEventListener("pointercancel", finish);
    window.addEventListener("blur", stop);
  };

  const canDrop = (targetId: string) => dragSourceRef.current !== null && dragSourceRef.current !== targetId
    && columns.some((column) => column.id === dragSourceRef.current);
  const drop = (event: DragEvent<HTMLButtonElement>, targetId: string) => {
    const sourceId = dragSourceRef.current;
    const valid = canDrop(targetId);
    dragSourceRef.current = null;
    if (!valid || sourceId === null) return;
    event.preventDefault();
    const target = event.currentTarget.getBoundingClientRect();
    onReorder(sourceId, targetId, event.clientX < target.left + target.width / 2);
  };

  const tabList = <div ref={navRef} className="result-columns-layout__nav" role="tablist" aria-label="结果栏导航">
      {columns.map((column, index) => <div className="result-columns-layout__tab-item" key={column.id}>
      {rename?.id === column.id ? <input autoFocus className="result-columns-layout__rename" aria-label={`标签名称 ${column.name}`} maxLength={120} value={rename.value}
        onFocus={(event) => event.currentTarget.select()} onChange={(event) => setRename({ id: column.id, value: event.target.value })}
        onBlur={() => setRename(null)}
        onKeyDown={(event) => {
          if (event.key !== "Enter" && event.key !== "Escape") return;
          event.preventDefault();
          if (event.key === "Enter" && rename.value.trim()) onRenameTab?.(column.id, rename.value.trim());
          setRename(null);
          requestAnimationFrame(() => tabRefs.current.get(column.id)?.focus());
        }} /> : <button
        ref={(element) => { if (element) tabRefs.current.set(column.id, element); else tabRefs.current.delete(column.id); }}
        id={tabId(column.id)}
        type="button"
        role="tab"
        aria-label={`切换到结果栏 ${column.name}`}
        title={column.name}
        aria-selected={column.id === focusedId}
        aria-controls={paneId(column.id)}
        tabIndex={column.id === currentRovingId ? 0 : -1}
        className={`result-columns-layout__tab${visibleIds.has(column.id) ? " is-visible" : ""}${column.pinned ? " is-pinned" : ""}${column.collapsed ? " is-collapsed" : ""}`}
        draggable
        onFocus={() => setRovingId(column.id)}
        onClick={() => onFocus(column.id)}
        onDoubleClick={() => { if (onRenameTab) setRename({ id: column.id, value: column.name }); }}
        onKeyDown={(event) => {
          if (event.key === "F2" && onRenameTab) {
            event.preventDefault();
            setRename({ id: column.id, value: column.name });
            return;
          }
          if (event.key === "Delete" && onCloseTab && !column.pinned && columns.length > 1) {
            event.preventDefault();
            onCloseTab(column.id);
            const next = columns[index + 1] ?? columns[index - 1];
            if (next) tabRefs.current.get(next.id)?.focus();
            return;
          }
          if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
          event.preventDefault();
          const next = columns[(index + (event.key === "ArrowRight" ? 1 : -1) + columns.length) % columns.length];
          setRovingId(next.id);
          tabRefs.current.get(next.id)?.focus();
        }}
        onDragStart={(event) => {
          dragSourceRef.current = column.id;
          if (event.dataTransfer) {
            event.dataTransfer.effectAllowed = "move";
            event.dataTransfer.setData("text/plain", column.id);
          }
        }}
        onDragOver={(event) => {
          if (!canDrop(column.id)) return;
          event.preventDefault();
          if (event.dataTransfer) event.dataTransfer.dropEffect = "move";
        }}
        onDrop={(event) => drop(event, column.id)}
        onDragEnd={() => { dragSourceRef.current = null; }}
      >{column.name}{navigationHost ? column.pinned ? " ·" : "" : `${column.pinned ? " · 已固定" : ""}${column.collapsed ? " · 已收起" : !visibleIds.has(column.id) ? " · 已隐藏" : ""}`}</button>}
      {navigationHost && onCloseTab && columns.length > 1 && !column.pinned ?
        <button className="result-columns-layout__close" type="button" title="关闭标签" aria-label={`关闭标签 ${column.name}`} onClick={() => onCloseTab(column.id)}>×</button> : null}
      </div>)}
    </div>;

  let precedingWeight = 0;
  return <div className="result-columns-layout">
    {navigationHost ? createPortal(<>{tabList}<button className="search-tabs__add" type="button" aria-label="新建搜索" title="新建搜索" onClick={onNewTab}>+</button></>, navigationHost)
      : columns.length > 1 ? tabList : null}
    <div ref={wrapperRef} className="result-columns-layout__panes" role="group" aria-label="结果栏布局"
      style={{ gridTemplateColumns: visibleColumns.length === 1 ? "minmax(0, 1fr)"
        : visibleColumns.map((column) => `minmax(0, ${resultColumnWeight(weights, column.id)}fr)`).join(" ") }}>
      {columns.map((column) => <div key={`pane-${column.id}`}
        ref={(element) => { if (element) paneRefs.current.set(column.id, element); else paneRefs.current.delete(column.id); }}
        id={paneId(column.id)}
        className="result-columns-layout__pane"
        role="tabpanel"
        aria-label={`结果栏内容 ${column.name}`}
        data-result-column-id={column.id}
        hidden={!visibleIds.has(column.id)}
      >{renderColumn(column.id)}</div>)}
      {visibleColumns.slice(0, -1).map((leftColumn, index) => {
        const rightColumn = visibleColumns[index + 1];
        const leftWeight = resultColumnWeight(weights, leftColumn.id);
        const pairWeight = leftWeight + resultColumnWeight(weights, rightColumn.id);
        precedingWeight += leftWeight;
        return <div key={`separator-${JSON.stringify([leftColumn.id, rightColumn.id])}`}
          ref={(element) => { if (element) separatorRefs.current.set(leftColumn.id, element); else separatorRefs.current.delete(leftColumn.id); }}
          className="result-columns-layout__separator"
          role="separator"
          aria-label={`调整${leftColumn.name}与${rightColumn.name}的栏宽`}
          aria-orientation="vertical"
          aria-controls={`${paneId(leftColumn.id)} ${paneId(rightColumn.id)}`}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.round(leftWeight / pairWeight * 100)}
          aria-valuetext={`左栏占相邻两栏的 ${Math.round(leftWeight / pairWeight * 100)}%`}
          tabIndex={0}
          style={{ left: `calc(${precedingWeight / totalWeight * 100}% - 3px)` }}
          onMouseDown={(event) => startResize(event, leftColumn.id, rightColumn.id, false)}
          onPointerDown={(event) => startResize(event, leftColumn.id, rightColumn.id, true)}
          onKeyDown={(event) => {
            if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
            event.preventDefault();
            const { leftWidth, rightWidth } = pairWidths(leftColumn.id, rightColumn.id);
            setWeights((previous) => resizeResultColumnPair(previous, leftColumn.id, rightColumn.id,
              leftWidth, rightWidth, event.key === "ArrowRight" ? 24 : -24));
          }}
          onDoubleClick={() => {
            const { leftWidth, rightWidth } = pairWidths(leftColumn.id, rightColumn.id);
            if (leftWidth + rightWidth < 600) return;
            setWeights((previous) => equalizeResultColumnPair(previous, leftColumn.id, rightColumn.id));
          }}
        />;
      })}
    </div>
  </div>;
}

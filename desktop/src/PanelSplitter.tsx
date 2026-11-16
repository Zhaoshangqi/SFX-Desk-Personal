import { useRef } from "react";
import { panelBounds } from "./layout-model";

interface Props { side: "left" | "right"; width: number; onResize: (width: number) => void }
export default function PanelSplitter({ side, width, onResize }: Props) {
  const gesture = useRef<{ start: number; width: number } | null>(null);
  const direction = side === "left" ? 1 : -1;
  const bounds = panelBounds[side];
  return <div className="panel-splitter" role="separator" aria-label={side === "left" ? "资源栏宽度" : "详情栏宽度"} aria-orientation="vertical" aria-valuemin={bounds.min} aria-valuemax={bounds.max} aria-valuenow={width} tabIndex={0}
    onPointerDown={(event) => { if (event.button !== 0) return; event.preventDefault(); gesture.current = { start: event.clientX, width }; event.currentTarget.setPointerCapture(event.pointerId); }}
    onPointerMove={(event) => { if (gesture.current) onResize(gesture.current.width + direction * (event.clientX - gesture.current.start)); }}
    onPointerUp={(event) => { gesture.current = null; if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId); }}
    onPointerCancel={() => { if (gesture.current) onResize(gesture.current.width); gesture.current = null; }}
    onLostPointerCapture={() => { gesture.current = null; }}
    onKeyDown={(event) => {
      const next = event.key === "Home" ? bounds.min : event.key === "End" ? bounds.max : event.key === "ArrowLeft" ? width - direction * 10 : event.key === "ArrowRight" ? width + direction * 10 : null;
      if (next !== null) { event.preventDefault(); onResize(next); }
    }} />;
}

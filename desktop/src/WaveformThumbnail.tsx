import { memo, useEffect, useMemo, useRef, useState, type RefObject } from "react";
import type { AudioFileRecord } from "./contracts";
import type { DesktopApi } from "./lib/backend";
import { thumbnailKey, thumbnailQueue, type ThumbnailState } from "./thumbnail-queue";

interface Props { api: DesktopApi; file: AudioFileRecord; root: RefObject<HTMLDivElement | null> }
const pending: ThumbnailState = { status: "pending" };

export default memo(function WaveformThumbnail({ api, file, root }: Props) {
  const element = useRef<HTMLSpanElement>(null);
  const key = thumbnailKey(file);
  const [loaded, setLoaded] = useState<{ key: string; api: DesktopApi; state: ThumbnailState } | null>(null);
  const state = loaded?.key === key && loaded.api === api ? loaded.state : pending;
  useEffect(() => {
    if (!element.current || typeof IntersectionObserver === "undefined") return;
    let current = true;
    let unsubscribe: (() => void) | undefined;
    const observer = new IntersectionObserver((entries) => {
      if (!current) return;
      const visible = entries.some((entry) => entry.target === element.current && entry.isIntersecting);
      if (visible && !unsubscribe) {
        unsubscribe = thumbnailQueue(api).subscribe(file, (value) => { if (current) setLoaded({ key, api, state: value }); });
      } else if (!visible && unsubscribe) { unsubscribe(); unsubscribe = undefined; }
    }, { root: root.current, threshold: 0 });
    observer.observe(element.current);
    return () => { current = false; observer.disconnect(); unsubscribe?.(); };
  }, [api, key, root, file]);
  const peaks = state.status === "ready" ? state.value.peaks : null;
  const path = useMemo(() => {
    if (!peaks) return "";
    const maximum = Math.max(...peaks) || 1;
    return peaks.map((peak, index) => {
      const position = (index + .5) * 96 / peaks.length;
      const height = peak / maximum * 10;
      return `M${position.toFixed(2)},${(12 - height).toFixed(2)}V${(12 + height).toFixed(2)}`;
    }).join("");
  }, [peaks]);
  const title = state.status === "ready" ? "真实音频波形 · 单击试听，直接拖动到 DAW" : state.status === "error" ? `波形读取失败：${state.error}` : state.status === "loading" ? "正在读取波形，不影响搜索和试听" : "波形等待后台加载";
  return <span ref={element} className="result-waveform" aria-label={`波形 ${file.fileName}`} data-state={state.status} title={title}>
    {peaks ? <svg viewBox="0 0 96 24" preserveAspectRatio="none" aria-hidden="true"><path d={path} stroke="currentColor" strokeWidth={Math.max(.8, 96 / peaks.length)} /></svg> : <span aria-hidden="true">{state.status === "error" ? "—" : "…"}</span>}
  </span>;
});

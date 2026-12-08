import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import type { AudioFileRecord, SearchResponse } from "./contracts";
import type { DesktopApi, NativeTransferOperation } from "./lib/backend";
import { requestError } from "./lib/request-scheduling";
import {
  addPin, isDragMovement, PIN_KEY, PIN_LIMIT, QuickRequests, readPins, samePin, searchInput,
  startWholeFileDrag, stepResult, type QuickMode, type QuickPin,
} from "./quick-search-model";
import { transferOutcomeMessage } from "./transfer-model";
import { usePreviewVolume } from "./use-preview-volume";
import { useAppearance } from "./appearance";

type Shortcut = { shortcut: string | null; reason: string | null };
type WindowControls = {
  shortcut(): Promise<Shortcut>;
  hide(): Promise<void>;
  onHidden(notify: () => void): Promise<() => void>;
};
type Gesture = { pointerId: number; x: number; y: number };
type Preview = { fileId: number; path: string };
const OWNER = "quick_search";

export default function QuickSearch({ api, windowControls }: { api: DesktopApi; windowControls: WindowControls }) {
  useAppearance();
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<QuickMode>("keyword");
  const [pins, setPins] = useState(() => {
    try { return readPins(localStorage.getItem(PIN_KEY)); } catch { return []; }
  });
  const [shortcut, setShortcut] = useState<Shortcut | null>(null);
  const [windowError, setWindowError] = useState("");
  const [pinError, setPinError] = useState("");
  const [searchError, setSearchError] = useState("");
  const [previewError, setPreviewError] = useState("");
  const [transferError, setTransferError] = useState("");
  const [transferStatus, setTransferStatus] = useState("");
  const [response, setResponse] = useState<SearchResponse | null>(null);
  const [searching, setSearching] = useState(false);
  const [index, setIndex] = useState(-1);
  const [preparing, setPreparing] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [transferring, setTransferring] = useState(false);
  const [volume, setVolume] = usePreviewVolume();
  const [requests] = useState(() => new QuickRequests());
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const audio = useRef<HTMLAudioElement>(null);
  const audioEpoch = useRef(0);
  const previewFile = useRef<number | null>(null);
  const gesture = useRef<Gesture | null>(null);
  const operation = useRef<NativeTransferOperation | null>(null);
  const selected = response?.results[index];
  const pin = { query: query.trim(), mode };
  const isPinned = pins.some((item) => samePin(item, pin));
  const pinDisabled = !pin.query || (!isPinned && pins.length >= PIN_LIMIT);

  function stopPreview() {
    requests.cancel("preview");
    audioEpoch.current++;
    previewFile.current = null;
    const player = audio.current;
    if (player?.hasAttribute("src")) {
      player.pause();
      player.removeAttribute("src");
      player.load();
    }
    setPreparing(false);
    setPlaying(false);
  }

  useEffect(() => {
    let active = true;
    let unlisten: (() => void) | undefined;
    const focusQuery = () => input.current?.focus({ preventScroll: true });
    const hide = () => {
      requests.cancel("search");
      setSearching(false);
      operation.current?.cancelBeforeStart?.();
      gesture.current = null;
      stopPreview();
    };
    window.addEventListener("focus", focusQuery);
    window.addEventListener("blur", stopPreview);
    window.addEventListener("pagehide", hide);
    const player = audio.current;
    void windowControls.onHidden(hide).then((remove) => {
      if (active) unlisten = remove;
      else remove();
    }, (error) => {
      if (active) setWindowError(`无法监听浮窗状态：${requestError(error).message}`);
    });
    void windowControls.shortcut().then((status) => {
      if (active) setShortcut(status);
    }, (error) => {
      if (active) setShortcut({ shortcut: null, reason: requestError(error).message });
    });
    focusQuery();
    return () => {
      active = false;
      unlisten?.();
      window.removeEventListener("focus", focusQuery);
      window.removeEventListener("blur", stopPreview);
      window.removeEventListener("pagehide", hide);
      requests.clear();
      operation.current?.cancelBeforeStart?.();
      operation.current = null;
      audioEpoch.current++;
      player?.pause();
    };
  }, [requests, windowControls]);

  useEffect(() => { if (audio.current) audio.current.volume = volume; }, [volume]);

  function search(searchQuery: string, searchMode: QuickMode) {
    const params = searchInput(searchQuery, searchMode);
    if (!params) return;
    stopPreview();
    setSearchError("");
    setPreviewError("");
    setTransferError("");
    setTransferStatus("");
    setResponse(null);
    setIndex(-1);
    setSearching(true);
    requests.run("search", () => {
      if (!api.scheduledRequest) throw new Error("后台搜索不可用");
      return api.scheduledRequest<SearchResponse>("search", params, "search", OWNER);
    }, (result) => {
      setResponse(result);
      setIndex(result.results.length ? 0 : -1);
      setSearching(false);
      if (list.current) list.current.scrollTop = 0;
    }, (error) => {
      setSearchError(requestError(error).message);
      setSearching(false);
    });
  }

  function select(next: number, focusList = false) {
    if (next < 0) return;
    if (next !== index) {
      stopPreview();
      setPreviewError("");
      setIndex(next);
    }
    if (focusList) {
      list.current?.focus({ preventScroll: true });
      document.getElementById(`quick-result-${next}`)?.scrollIntoView({ block: "nearest" });
    }
  }

  function play(player: HTMLAudioElement) {
    const epoch = audioEpoch.current;
    void player.play().catch((error: unknown) => {
      if (audioEpoch.current === epoch) setPreviewError(`试听未开始：${requestError(error).message}`);
    });
  }

  function togglePreview() {
    const player = audio.current;
    if (!selected || selected.available === false || !player) return;
    setPreviewError("");
    if (preparing) { stopPreview(); return; }
    if (previewFile.current === selected.id) {
      if (player.paused) play(player);
      else player.pause();
      return;
    }
    const id = selected.id;
    stopPreview();
    setPreparing(true);
    requests.run("preview", () => {
      if (!api.scheduledRequest) throw new Error("后台试听不可用");
      return api.scheduledRequest<Preview>("preview", { file_id: id }, "preview", OWNER);
    }, (preview) => {
      setPreparing(false);
      if (preview.fileId !== id || !preview.path) {
        setPreviewError("试听文件与选择不匹配");
        return;
      }
      try {
        player.src = api.toAssetUrl(preview.path);
        previewFile.current = id;
        play(player);
      } catch (error) { setPreviewError(`无法打开试听：${requestError(error).message}`); }
    }, (error) => {
      setPreparing(false);
      setPreviewError(`无法准备试听：${requestError(error).message}`);
    });
  }

  function togglePin() {
    if (pinDisabled) return;
    const next = isPinned ? pins.filter((item) => !samePin(item, pin)) : addPin(pins, pin);
    try {
      localStorage.setItem(PIN_KEY, JSON.stringify(next));
      setPins(next);
      setPinError("");
    } catch { setPinError("无法写入本地固定搜索"); }
  }

  function activatePin(value: QuickPin) {
    setQuery(value.query);
    setMode(value.mode);
    search(value.query, value.mode);
    input.current?.focus();
  }

  function beginGesture(event: ReactPointerEvent<HTMLButtonElement>) {
    if (event.button !== 0 || event.pointerType !== "mouse" || operation.current) return;
    gesture.current = { pointerId: event.pointerId, x: event.clientX, y: event.clientY };
    event.currentTarget.setPointerCapture(event.pointerId);
  }

  function moveGesture(event: ReactPointerEvent<HTMLButtonElement>, file: AudioFileRecord) {
    const start = gesture.current;
    if (!start || start.pointerId !== event.pointerId || operation.current) return;
    if (!isDragMovement(start, { x: event.clientX, y: event.clientY, buttons: event.buttons })) return;
    gesture.current = null;
    event.currentTarget.releasePointerCapture(event.pointerId);
    event.preventDefault();
    stopPreview();
    setTransferError("");
    setTransferStatus("");
    const drag = () => startWholeFileDrag(api.transferFiles?.bind(api), file);
    try {
      const active = drag();
      operation.current = active;
      setTransferring(true);
      void active.then((result) => {
        if (operation.current === active) setTransferStatus(transferOutcomeMessage(result));
      }, (error) => {
        if (operation.current === active) setTransferError(`拖放失败：${requestError(error).message}`);
      }).finally(() => {
        if (operation.current === active) {
          operation.current = null;
          setTransferring(false);
        }
      });
    } catch (error) { setTransferError(`拖放失败：${requestError(error).message}`); }
  }

  function close() {
    requests.clear();
    setSearching(false);
    operation.current?.cancelBeforeStart?.();
    gesture.current = null;
    stopPreview();
    setWindowError("");
    void windowControls.hide().catch((error) => setWindowError(`无法关闭浮窗：${requestError(error).message}`));
  }

  const transferable = Boolean(selected && selected.available !== false && api.transferFiles && !transferring);
  return <main className="quick-search" onKeyDown={(event) => {
    if (event.key !== "Escape" || event.nativeEvent.isComposing) return;
    event.preventDefault();
    close();
  }}>
    <header className="quick-header">
      <h1>音效快搜</h1>
      {shortcut?.shortcut ? <kbd>{shortcut.shortcut}</kbd>
        : shortcut ? <span className="quick-warning" title={shortcut.reason ?? undefined}>全局快捷键不可用</span> : null}
    </header>
    <form className="quick-form" onSubmit={(event) => { event.preventDefault(); search(query, mode); }}>
      <input ref={input} aria-label="快搜查询" placeholder="door dur:<2s type:wav" value={query}
        onChange={(event) => setQuery(event.target.value)} onKeyDown={(event) => {
          if (!response?.results.length || event.nativeEvent.isComposing) return;
          if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            select(event.key === "ArrowDown" ? Math.max(index, 0) : response.results.length - 1, true);
          }
        }} />
      <select aria-label="检索模式" value={mode} onChange={(event) => setMode(event.target.value === "hybrid" ? "hybrid" : "keyword")}>
        <option value="keyword">关键词</option>
        <option value="hybrid">混合</option>
      </select>
      <button type="submit" className="quick-primary" disabled={!query.trim()}>搜索</button>
      <button type="button" aria-label={isPinned ? "取消固定搜索" : "固定搜索"} aria-pressed={isPinned}
        title={isPinned ? "取消固定搜索" : pins.length >= PIN_LIMIT ? "固定栏已满" : "固定搜索"}
        disabled={pinDisabled} onClick={togglePin}>{isPinned ? "★" : "☆"}</button>
    </form>
    {pins.length > 0 && <nav className="quick-pins" aria-label="固定搜索">
      {pins.map((value) => <button type="button" key={JSON.stringify(value)} onClick={() => activatePin(value)}
        title={`${value.query} · ${value.mode === "hybrid" ? "混合" : "关键词"}`}>{value.query}<small>{value.mode === "hybrid" ? "混合" : "词"}</small></button>)}
    </nav>}
    <div className="quick-results-head">
      <span>素材</span><span role="status">{searching ? "搜索中…" : response ? `${response.results.length}${response.hasMore ? ` / ${response.total}` : ""} 条` : ""}</span>
    </div>
    <div className="quick-results" role="listbox" ref={list} aria-label="快搜结果" tabIndex={response?.results.length ? 0 : -1}
      aria-busy={searching} aria-activedescendant={selected ? `quick-result-${index}` : undefined} onKeyDown={(event) => {
        if (event.key === "ArrowDown" || event.key === "ArrowUp") {
          event.preventDefault();
          select(stepResult(index, event.key === "ArrowDown" ? 1 : -1, response?.results.length ?? 0), true);
        } else if (!event.repeat && (event.key === "Enter" || event.key === " ")) {
          event.preventDefault();
          togglePreview();
        }
      }}>
      {response?.results.map((file, i) => <div className="quick-row" key={file.id} id={`quick-result-${i}`}
        role="option" aria-selected={i === index} onClick={() => select(i, true)} title={file.fileName}>
        <span className="quick-name">{file.fileName}</span>
        <span className="quick-file-meta">{file.available === false ? "离线" : file.extension.toUpperCase()}</span>
        <span className="quick-duration">{file.durationMs == null ? "—" : `${(file.durationMs / 1000).toFixed(2)} s`}</span>
      </div>)}
      {response && response.results.length === 0 && <p className="quick-empty">未找到匹配素材</p>}
    </div>
    {response?.warning && <p className="quick-message quick-warning" role="status">{response.warning}</p>}
    {searchError && <p className="quick-message quick-error" role="alert">搜索失败：{searchError}</p>}
    {previewError && <p className="quick-message quick-error" role="alert">{previewError}</p>}
    {transferError && <p className="quick-message quick-error" role="alert">{transferError}</p>}
    {transferStatus && <p className="quick-message" role="status">{transferStatus}</p>}
    {pinError && <p className="quick-message quick-error" role="alert">{pinError}</p>}
    {windowError && <p className="quick-message quick-error" role="alert">{windowError}</p>}
    <footer className="quick-preview">
      <button type="button" className="quick-play" title="试听所选素材 (Space)" aria-label={preparing ? "取消准备试听" : playing ? "暂停试听" : "试听所选素材"}
        disabled={!selected || selected.available === false} onClick={togglePreview}>{preparing || playing ? "⏸" : "▶"}</button>
      <span className="quick-selected" title={selected?.fileName}>{preparing ? "准备试听…" : selected?.fileName ?? "未选择素材"}</span>
      <input type="range" className="quick-volume" aria-label="试听音量" min={0} max={1} step={0.01}
        value={volume} onChange={(event) => setVolume(event.currentTarget.valueAsNumber)} />
      <button type="button" className="quick-drag" aria-label="拖出整文件" disabled={!transferable}
        title="拖出整文件" onPointerDown={beginGesture}
        onPointerMove={(event) => { if (selected) moveGesture(event, selected); }}
        onPointerUp={() => { gesture.current = null; }}
        onPointerCancel={() => { gesture.current = null; }}
        onLostPointerCapture={() => { gesture.current = null; }}>{transferring ? "拖放中…" : "拖出整文件"}</button>
    </footer>
    <audio ref={audio} preload="none" onPlaying={() => setPlaying(true)} onPause={() => setPlaying(false)}
      onEnded={() => setPlaying(false)} onError={() => {
        if (previewFile.current !== null) {
          stopPreview();
          setPreviewError("无法播放试听音频，请重试");
        }
      }} />
    {!api.transferFiles && <p className="quick-message quick-warning" role="status">原生文件拖放不可用</p>}
  </main>;
}

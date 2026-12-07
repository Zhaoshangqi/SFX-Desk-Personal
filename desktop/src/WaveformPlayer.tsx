import { useEffect, useMemo, useRef, useState, type DragEvent, type PointerEvent, type RefObject } from "react";
import type { AudioFileRecord } from "./contracts";
import type { DesktopApi } from "./lib/backend";
import { acceptedTransferAction, transferOutcomeMessage } from "./transfer-model";
import { WaveformChannels, waveformGeometry } from "./waveform-geometry";
import { useWaveformClock } from "./use-waveform-clock";
import { useRegionPreview } from "./use-region-preview";
import { PreviewAudioEnvelope } from "./preview-audio-envelope";
import { auditionLevelGain } from "./audition-level";
import "./styles/waveform.css";

export interface PreviewData {
  path: string;
  duration: number;
  peaks: number[];
  channels?: number;
  sampleRate?: number;
  channelPeaks?: number[][];
  sourceIdentity?: string;
  fileId?: number;
}

interface Range { start: number; end: number }
interface Clip { token: string; path: string; duration: number; sampleRate: number; channels: number; previewPath?: string; reversed?: boolean }
interface TransferTarget { fileId: number; token?: string }
interface Gesture {
  anchor: number;
  clientX: number;
  clientY: number;
  pointerId: number;
  element: HTMLDivElement;
  range: Range | null;
  kind: "create" | "start" | "end" | "move" | "transfer" | "blocked";
  sourceKey: string;
  selectionKey: string;
  target?: TransferTarget;
  requiresCtrl?: boolean;
  moved?: boolean;
}
interface Props {
  file: AudioFileRecord;
  preview: PreviewData;
  api: DesktopApi;
  audioRef: RefObject<HTMLAudioElement | null>;
  onPlayed: () => void;
  active?: boolean;
  stopSignal?: number;
  autoPlaySignal?: number;
  matchAuditionLevel?: boolean;
  volume?: number;
  onVolumeChange?: (volume: number) => void;
  placeholder?: boolean;
  loadingMessage?: string;
  previewError?: string | null;
}

export default function WaveformPlayer({ file, preview, api, audioRef, onPlayed, active = true, stopSignal = 0, autoPlaySignal = 0, matchAuditionLevel = false, volume: sharedVolume, onVolumeChange, placeholder = false, loadingMessage = "", previewError }: Props) {
  const [selection, setSelection] = useState<Range | null>(null);
  const [reverseSource, setReverseSource] = useState("");
  const [view, setView] = useState<Range>({ start: 0, end: preview.duration });
  const [loop, setLoop] = useState(false);
  const [playingRegion, setPlayingRegion] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [waitingForRegion, setWaitingForRegion] = useState(false);
  const pendingRegion = useRef("");
  const [localVolume, setVolume] = useState(1);
  const volume = sharedVolume ?? localVolume;
  const [audioEnvelope] = useState(() => new PreviewAudioEnvelope());
  const playbackTarget = useRef<"main" | "region">("main");
  const playIntent = useRef<{ element: HTMLAudioElement; epoch: number } | null>(null);
  const readySource = useRef("");
  const regionRef = useRef<HTMLAudioElement | null>(null);
  const lastStopSignal = useRef(stopSignal);
  const [clip, setClip] = useState<{ key: string; value: Clip } | null>(null);
  const preparedClips = useRef({ source: "", api, entries: new Map<string, Promise<Clip>>() });
  const [message, setMessage] = useState("");
  const [clipError, setClipError] = useState("");
  const [preparation, setPreparation] = useState<{ key: string; attempt: number; error: string } | null>(null);
  const [prepareAttempt, setPrepareAttempt] = useState(0);
  const [transferring, setTransferring] = useState(false);
  const transferPending = useRef(false);
  const cancelTransfer = useRef<(() => void) | undefined>(undefined);
  const mounted = useRef(true);
  const playbackSequence = useRef(0);
  const consumedSpace = useRef(false);
  const [gesturing, setGesturing] = useState(false);
  const drag = useRef<Gesture | null>(null);
  const [draftStart, setDraftStart] = useState("0");
  const [draftEnd, setDraftEnd] = useState(String(preview.duration));
  const sourceKey = JSON.stringify([file.id, file.path, preview.sourceIdentity || preview.path, preview.fileId, preview.duration]);
  if (preparedClips.current.source !== sourceKey || preparedClips.current.api !== api) {
    preparedClips.current = { source: sourceKey, api, entries: new Map() };
  }
  const reverse = reverseSource === sourceKey;
  const wholeFileReverse = reverse && !selection;
  const playRange = selection ?? (reverse ? { start: 0, end: preview.duration } : null);
  const sourceMatches = preview.fileId === undefined || preview.fileId === file.id;
  const sourceAvailable = active && sourceMatches && file.available !== false;
  const playable = sourceAvailable && Boolean(preview.path);
  const levelGain = useMemo(() => matchAuditionLevel && playable ? auditionLevelGain(preview.peaks, preview.channels) : 1,
    [matchAuditionLevel, playable, preview.peaks, preview.channels]);
  const mainGain = useRef(levelGain);
  const audition = useRef({ sourceKey, api, signal: autoPlaySignal, pending: autoPlaySignal > 0 && sourceAvailable, placeholder, fileId: file.id, path: file.path });
  const reversedStart = reverse && playRange && preview.duration > 0 ? playRange.start / preview.duration : undefined;
  const reversedEnd = reverse && playRange && preview.duration > 0 ? playRange.end / preview.duration : undefined;
  const geometry = useMemo(() => waveformGeometry(preview, reversedStart !== undefined && reversedEnd !== undefined ? { start: reversedStart, end: reversedEnd } : undefined),
    [preview.channels, preview.channelPeaks, preview.peaks, reversedStart, reversedEnd]);
  const { hasChannelPeaks } = geometry;
  const { position, playheadRef, timeRef, setPosition, syncPosition } = useWaveformClock({ audioRef, regionRef, playbackTarget, sourceKey, lifetime: api, duration: preview.duration, selection: playRange, view, running: playing && sourceAvailable });
  const selectionKey = playRange ? `${sourceKey}:${playRange.start}:${playRange.end}${reverse ? ":reverse" : ""}` : "";
  useEffect(() => () => cancelTransfer.current?.(), [api, sourceKey, selectionKey, active]);
  const span = Math.max(.001, view.end - view.start);
  const percent = (time: number) => (time - view.start) / span * 100;
  const validRange = (range: Range) => Number.isFinite(range.start) && Number.isFinite(range.end) && range.start >= 0 && range.end <= preview.duration + .000001 && range.end > range.start;
  const invalidBoundary = draftStart === "" || draftEnd === "" || !validRange({ start: Number(draftStart), end: Number(draftEnd) });
  const clipReady = Boolean(sourceMatches && preview.sourceIdentity && playRange && validRange(playRange) && selectionKey && clip?.key === selectionKey && clip.value.token && !invalidBoundary);
  const ready = clipReady && !gesturing;
  const prepareError = preparation?.key === selectionKey ? preparation.error : "";
  const auditionAvailable = sourceAvailable && Boolean(playRange && validRange(playRange)) && !invalidBoundary;
  const auditionAllowed = auditionAvailable && !gesturing;
  const regionRoute = useRef({ key: selectionKey, api, fast: false });
  if (regionRoute.current.key !== selectionKey || regionRoute.current.api !== api) {
    regionRoute.current = { key: selectionKey, api, fast: Boolean(api.scheduledRequest && preview.path && preview.sourceIdentity) };
  } else if (!regionRoute.current.fast && auditionAllowed && api.scheduledRequest && preview.path && preview.sourceIdentity
    && playbackTarget.current === "main" && !playing && !pendingRegion.current && !playIntent.current && !audition.current.pending
    && !(ready && clip?.value.previewPath)) {
    regionRoute.current.fast = true;
  }
  const fastRegion = regionRoute.current.fast;
  // A click starts a pointer gesture before it seeks. Keep the whole-file proxy loaded until the range actually changes.
  const regionPreview = useRegionPreview(api, selectionKey, fastRegion && auditionAvailable && (wholeFileReverse || !gesturing), file.id, preview.sourceIdentity, playRange, reverse);
  const regionPath = fastRegion ? regionPreview.value?.previewPath : clipReady && (wholeFileReverse || !gesturing) ? clip?.value.previewPath : undefined;
  const regionPlayable = auditionAllowed && Boolean(regionPath);
  const canQueueRegion = fastRegion && auditionAllowed && !regionPreview.error;
  const canStartPlayback = !invalidBoundary && !gesturing && (playRange ? regionPlayable : playable);
  const canTransferClip = ready && sourceAvailable && !transferring && Boolean(api.transferClip);
  const canTransferFile = sourceAvailable && !reverse && !transferring && !invalidBoundary && Boolean(api.transferFiles);
  const transferContext = useRef({ sourceKey, selectionKey, active });
  if (transferContext.current.sourceKey !== sourceKey || transferContext.current.selectionKey !== selectionKey || transferContext.current.active !== active) {
    transferContext.current = { sourceKey, selectionKey, active };
  }

  const endGesture = () => {
    const current = drag.current;
    drag.current = null;
    setGesturing(false);
    if (current?.kind === "transfer") setMessage("");
    if (current?.element.hasPointerCapture(current.pointerId)) current.element.releasePointerCapture(current.pointerId);
  };

  const pausePlayback = (after?: () => void) => {
    pendingRegion.current = ""; setWaitingForRegion(false);
    playbackSequence.current++;
    audition.current.pending = false;
    playIntent.current = null;
    const epoch = playbackSequence.current;
    const current = playbackTarget.current === "region" ? regionRef.current : audioRef.current;
    const other = playbackTarget.current === "region" ? audioRef.current : regionRef.current;
    if (other) audioEnvelope.stop(other);
    if (current) audioEnvelope.pause(current, () => { if (mounted.current && epoch === playbackSequence.current) after?.(); });
    else after?.();
    setPlaying(false); setPlayingRegion(false);
  };

  const select = (range: Range | null) => {
    pausePlayback();
    playbackTarget.current = "main";
    setSelection(range); setMessage(""); setClipError(""); setPlayingRegion(false);
    if (range) { setDraftStart(String(Number(range.start.toFixed(6)))); setDraftEnd(String(Number(range.end.toFixed(6)))); }
    else { setDraftStart("0"); setDraftEnd(String(preview.duration)); }
  };

  useEffect(() => {
    if (!sourceAvailable) { if (!placeholder) audition.current.pending = false; pendingRegion.current = ""; setWaitingForRegion(false); }
    if (!playable) readySource.current = "";
    if (!sourceAvailable || !playable && playbackTarget.current === "main") { playbackSequence.current++; playIntent.current = null; audioRef.current?.pause(); regionRef.current?.pause(); setPlaying(false); setPlayingRegion(false); endGesture(); }
  }, [playable, sourceAvailable, placeholder]);

  useEffect(() => {
    if (lastStopSignal.current === stopSignal) return;
    lastStopSignal.current = stopSignal;
    pausePlayback();
  }, [stopSignal, audioRef]);

  useEffect(() => {
    mounted.current = true;
    const region = regionRef.current;
    const main = audioRef.current;
    const cancelGesture = () => { consumedSpace.current = false; endGesture(); };
    window.addEventListener("blur", cancelGesture);
    return () => { mounted.current = false; playbackSequence.current++; playIntent.current = null; drag.current = null; main?.pause(); region?.pause(); window.removeEventListener("blur", cancelGesture); };
  }, []);

  useEffect(() => {
    pendingRegion.current = ""; setWaitingForRegion(false);
    playbackSequence.current++;
    playIntent.current = null;
    readySource.current = "";
    playbackTarget.current = "main";
    audioRef.current?.pause(); regionRef.current?.pause();
    setPlaying(false); setPlayingRegion(false); setPosition(0);
    endGesture();
    setSelection(null); setReverseSource(""); setClip(null); setPreparation(null); setMessage(""); setClipError("");
    setDraftStart("0"); setDraftEnd(String(preview.duration));
    setView({ start: 0, end: preview.duration });
    const main = audioRef.current;
    const region = regionRef.current;
    if (main) main.volume = volume;
    if (region) region.volume = volume;
    return () => { main?.pause(); region?.pause(); audioEnvelope.dispose(); };
  }, [sourceKey, api]);

  useEffect(() => {
    if (audioRef.current) audioRef.current.volume = volume;
    if (regionRef.current) regionRef.current.volume = volume;
  }, [volume, sourceKey, audioRef]);

  useEffect(() => {
    mainGain.current = levelGain;
    const main = audioRef.current;
    if (main && !main.paused && playbackTarget.current === "main") audioEnvelope.fadeIn(main, levelGain);
  }, [levelGain, audioRef, audioEnvelope]);

  useEffect(() => {
    if (!playRange || !validRange(playRange) || gesturing || invalidBoundary || !api.request || !sourceAvailable || !preview.sourceIdentity || clip?.key === selectionKey) return;
    if (preparation?.key === selectionKey && preparation.error && preparation.attempt === prepareAttempt) return;
    let current = true;
    setPreparation({ key: selectionKey, attempt: prepareAttempt, error: "" });
    const timer = setTimeout(() => {
      const entries = preparedClips.current.entries;
      let result = entries.get(selectionKey);
      if (!result) {
        result = Promise.resolve().then(() => api.request!<Clip>("prepare_clip", { file_id: file.id, start: playRange.start, end: playRange.end, source_identity: preview.sourceIdentity, ...(reverse ? { reverse: true } : {}) })).then((value) => {
          if (!value?.token || (value.reversed === true) !== reverse) throw new Error("片段未返回有效令牌或播放方向不匹配，请重试");
          return value;
        });
        entries.set(selectionKey, result);
        if (entries.size > 8) entries.delete(entries.keys().next().value!);
      }
      void result.then((value) => {
          if (current) { setClip({ key: selectionKey, value }); setPreparation(null); setMessage(reverse ? "反向片段已就绪" : "选区已就绪：直接拖动选区或下方按钮到 DAW；Alt 拖动平移选区"); }
        })
        .catch((reason) => {
          if (entries.get(selectionKey) === result) entries.delete(selectionKey);
          if (current) setPreparation({ key: selectionKey, attempt: prepareAttempt, error: String(reason) });
        });
    }, 300);
    return () => { current = false; clearTimeout(timer); };
  }, [selectionKey, gesturing, invalidBoundary, api, sourceKey, sourceAvailable, prepareAttempt]);

  const seek = (time: number) => {
    const value = Math.max(0, Math.min(preview.duration, time));
    if (wholeFileReverse && playbackTarget.current === "region" && regionRef.current) {
      regionRef.current.currentTime = value;
      setPosition(value);
      return;
    }
    pendingRegion.current = ""; setWaitingForRegion(false);
    playbackSequence.current++;
    audition.current.pending = false;
    playIntent.current = null;
    if (selection || invalidBoundary) { audioRef.current?.pause(); setPlaying(false); }
    if (playbackTarget.current === "region") setPlaying(false);
    playbackTarget.current = "main";
    regionRef.current?.pause(); setPlayingRegion(false);
    if (audioRef.current) audioRef.current.currentTime = value;
    setPosition(value);
  };

  const pointerTime = (event: PointerEvent<HTMLDivElement>) => {
    const bounds = event.currentTarget.getBoundingClientRect();
    return Math.max(view.start, Math.min(view.end, view.start + (event.clientX - bounds.left) / Math.max(1, bounds.width) * span));
  };
  const pointerDown = (event: PointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    endGesture();
    event.preventDefault();
    if (active && sourceMatches) event.currentTarget.focus({ preventScroll: true });
    const handle = (event.target as HTMLElement).dataset?.handle;
    const time = pointerTime(event);
    const insideSelection = selection && time >= selection.start && time <= selection.end;
    if (handle !== "start" && handle !== "end" && !event.altKey && (event.ctrlKey || insideSelection)) {
      const target = !active || !sourceMatches || file.available === false || invalidBoundary || transferPending.current ? undefined
        : playRange ? (ready && api.transferClip && clip ? { fileId: file.id, token: clip.value.token } : undefined)
        : api.transferFiles ? { fileId: file.id } : undefined;
      drag.current = { anchor: time, clientX: event.clientX, clientY: event.clientY, pointerId: event.pointerId, element: event.currentTarget, range: selection, kind: target ? "transfer" : "blocked", sourceKey, selectionKey, target, requiresCtrl: event.ctrlKey };
      event.currentTarget.setPointerCapture(event.pointerId);
      setMessage(target ? "按住左键继续拖动以开始传输" : transferPending.current ? "" : "当前内容尚未就绪；就绪后请重新拖动选区");
      return;
    }
    if (!active || !sourceMatches) return;
    const kind = handle === "start" || handle === "end" ? handle : "create";
    event.currentTarget.setPointerCapture(event.pointerId);
    drag.current = { anchor: pointerTime(event), clientX: event.clientX, clientY: event.clientY, pointerId: event.pointerId, element: event.currentTarget, range: selection, kind: event.altKey && selection ? "move" : kind, sourceKey, selectionKey };
    setGesturing(true);
  };
  const pointerMove = (event: PointerEvent<HTMLDivElement>) => {
    const current = drag.current;
    if (!current || current.pointerId !== event.pointerId) return;
    if (!(event.buttons & 1) || current.sourceKey !== sourceKey || !active) { endGesture(); return; }
    if (current.kind === "blocked") return;
    if (current.kind === "transfer") {
      if (current.selectionKey !== selectionKey || current.requiresCtrl && !event.ctrlKey) { endGesture(); return; }
      if (Math.hypot(event.clientX - current.clientX, event.clientY - current.clientY) < 4) return;
      const target = current.target;
      endGesture();
      if (target && (!target.token || ready && clip?.value.token === target.token)) void transfer(false, target);
      return;
    }
    if (Math.abs(event.clientX - current.clientX) < 3) return;
    current.moved = true;
    const time = pointerTime(event);
    let range = { start: Math.min(current.anchor, time), end: Math.max(current.anchor, time) };
    if (current.range && current.kind === "start") range = { start: Math.min(time, current.range.end - .000001), end: current.range.end };
    if (current.range && current.kind === "end") range = { start: current.range.start, end: Math.max(time, current.range.start + .000001) };
    if (current.range && current.kind === "move") {
      const duration = current.range.end - current.range.start;
      const start = Math.max(0, Math.min(preview.duration - duration, current.range.start + time - current.anchor));
      range = { start, end: start + duration };
    }
    if (validRange(range)) select(range);
  };
  const pointerUp = (event: PointerEvent<HTMLDivElement>) => {
    if (!drag.current || drag.current.pointerId !== event.pointerId) return;
    if (!drag.current.moved && Math.hypot(event.clientX - drag.current.clientX, event.clientY - drag.current.clientY) < 3 && !drag.current.requiresCtrl
      && ["create", "transfer", "blocked"].includes(drag.current.kind)) {
      const time = pointerTime(event);
      if (selection && (time < selection.start || time > selection.end)) select(null);
      seek(time);
    }
    endGesture();
  };
  const editBoundary = (kind: "start" | "end", value: string) => {
    pausePlayback();
    endGesture();
    const start = kind === "start" ? value : draftStart;
    const end = kind === "end" ? value : draftEnd;
    setDraftStart(start); setDraftEnd(end);
    const range = { start: Number(start), end: Number(end) };
    setSelection(start !== "" && end !== "" && validRange(range) ? range : null);
    playbackTarget.current = "main";
    setMessage(""); setClipError(""); setPlayingRegion(false);
  };
  const startPlayback = async (element: HTMLAudioElement, target: "main" | "region", restart: boolean) => {
    if (!mounted.current || !canStartPlayback || target === "main" && playRange || target === "region" && !regionPlayable) return;
    const initialSeek = target === "region" && wholeFileReverse && playbackTarget.current !== "region" ? position.current : null;
    pendingRegion.current = ""; setWaitingForRegion(false);
    audition.current.pending = false;
    const epoch = ++playbackSequence.current;
    playIntent.current = { element, epoch };
    playbackTarget.current = target;
    if (target === "main") regionRef.current?.pause(); else audioRef.current?.pause();
    element.volume = audioRef.current?.volume ?? volume;
    element.muted = audioRef.current?.muted ?? false;
    setPlayingRegion(target === "region"); setPlaying(true); setClipError("");
    const beginPlayback = async () => {
      if (!mounted.current || epoch !== playbackSequence.current) return;
      playIntent.current = { element, epoch };
      setPlayingRegion(target === "region"); setPlaying(true);
      try {
        const resumed = audioEnvelope.prepare(element);
        if (restart || element.ended) element.currentTime = 0;
        else if (initialSeek !== null) element.currentTime = initialSeek;
        setPosition((target === "region" ? playRange?.start ?? 0 : 0) + element.currentTime);
        await Promise.all([resumed, element.play()]);
        if (!mounted.current || epoch !== playbackSequence.current) {
          if (playIntent.current?.element !== element || playIntent.current.epoch === epoch) element.pause();
          return;
        }
        audioEnvelope.fadeIn(element, target === "main" ? mainGain.current : 1);
        onPlayed();
      } catch (reason) {
        if (mounted.current && epoch === playbackSequence.current) { playIntent.current = null; audioEnvelope.stop(element); setPlaying(false); setClipError(String(reason)); }
      }
    };
    if (restart && !element.paused) audioEnvelope.pause(element, () => { void beginPlayback(); });
    else return beginPlayback();
  };
  const playRegion = () => {
    const region = regionRef.current;
    if (!playRange || !region) return;
    if (!regionPlayable) {
      if (canQueueRegion) { pendingRegion.current = selectionKey; setWaitingForRegion(true); }
      return;
    }
    return startPlayback(region, "region", !wholeFileReverse);
  };
  useEffect(() => {
    if (pendingRegion.current !== selectionKey) return;
    if (regionPreview.error) { pendingRegion.current = ""; setWaitingForRegion(false); }
    else if (regionPlayable) void playRegion();
  }, [selectionKey, regionPlayable, regionPreview.error]);
  const togglePlayback = () => {
    audition.current.pending = false;
    const element = playbackTarget.current === "region" ? regionRef.current : audioRef.current;
    if (!element) return;
    if (pendingRegion.current || playing || !element.paused && !audioEnvelope.isPausing(element)) {
      pausePlayback();
    } else if (playRange) void playRegion();
    else if (canStartPlayback && audioRef.current) void startPlayback(audioRef.current, "main", false);
  };
  const tryAutoplay = () => {
    const main = audioRef.current;
    if (audition.current.pending && audition.current.sourceKey === sourceKey && playRange) {
      if (regionPlayable) void playRegion();
      return;
    }
    if (audition.current.pending && audition.current.sourceKey === sourceKey && playable && main
      && (readySource.current === sourceKey || main.readyState >= 2)) void startPlayback(main, "main", true);
  };
  useEffect(() => {
    const previous = audition.current;
    if (previous.sourceKey !== sourceKey || previous.api !== api || previous.signal !== autoPlaySignal || previous.placeholder !== placeholder) {
      const awaitingThisFile = previous.pending && previous.placeholder && previous.fileId === file.id && previous.path === file.path;
      audition.current = { sourceKey, api, signal: autoPlaySignal, placeholder, fileId: file.id, path: file.path,
        pending: (sourceAvailable || placeholder) && autoPlaySignal > 0 && previous.api === api && (awaitingThisFile || previous.signal !== autoPlaySignal) };
    }
    tryAutoplay();
  }, [sourceKey, api, autoPlaySignal, playable, sourceAvailable, regionPlayable, placeholder]);
  useEffect(() => {
    const keyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.code !== "Space" && event.key !== " " || event.isComposing || event.keyCode === 229
        || event.ctrlKey || event.altKey || event.shiftKey || event.metaKey) return;
      const target = event.target;
      if (target instanceof Element && target.closest("[data-audition-controls]")) return;
      if (Array.from(document.querySelectorAll('[role="dialog"][aria-modal="true"], dialog[open]')).some((dialog) => !dialog.closest('[hidden], [aria-hidden="true"]'))) return;
      if (target instanceof Element && target.closest('input:not([type="checkbox"]):not([type="button"]):not([type="submit"]):not([type="reset"]), textarea, select, summary, a[href], [role="dialog"], [contenteditable]:not([contenteditable="false"]), [role="slider"], [role="textbox"], [role="combobox"], [role="spinbutton"], [role="menu"], [role="menubar"], [role="menuitem"], [role="menuitemcheckbox"], [role="menuitemradio"], [aria-haspopup="menu"], [role="tab"], [role="radio"], [role="option"], [role="listbox"], audio[controls], video[controls]')) return;
      if (target instanceof Element && target.closest('[role="treeitem"]') && !target.closest('button, input[type="checkbox"], input[type="button"], input[type="submit"], input[type="reset"], [role="button"], [role="checkbox"], [role="switch"]')) return;
      if (!active) return;
      event.preventDefault(); consumedSpace.current = true;
      if (!event.repeat) togglePlayback();
    };
    const keyUp = (event: KeyboardEvent) => {
      if (!consumedSpace.current || event.code !== "Space" && event.key !== " ") return;
      consumedSpace.current = false;
      event.preventDefault();
    };
    window.addEventListener("keydown", keyDown, true);
    window.addEventListener("keyup", keyUp, true);
    return () => { window.removeEventListener("keydown", keyDown, true); window.removeEventListener("keyup", keyUp, true); };
  });
  const updatePlayback = () => {
    const audio = audioRef.current;
    if (!audio) return;
    if (playbackTarget.current === "main") syncPosition(audio.currentTime);
  };
  const transfer = async (clipboard: boolean, target?: TransferTarget) => {
    if (transferPending.current || !active || !sourceMatches || file.available === false || invalidBoundary) return;
    const selectedTarget = target ?? (ready && clip ? { fileId: file.id, token: clip.value.token } : undefined);
    if (!selectedTarget || (selectedTarget.token ? !api.transferClip : reverse || !api.transferFiles)) return;
    const context = transferContext.current;
    transferPending.current = true;
    setTransferring(true); setClipError(""); setMessage("");
    try {
      const operation = selectedTarget.token ? api.transferClip!(selectedTarget.token, clipboard) : api.transferFiles!([selectedTarget.fileId], clipboard);
      cancelTransfer.current = operation.cancelBeforeStart;
      const result = await operation;
      const feedback = transferOutcomeMessage(result);
      const action = acceptedTransferAction(result, clipboard);
      if (mounted.current && transferContext.current === context) setMessage(feedback);
      if (action && api.request) void Promise.resolve().then(() => api.request!("record_interaction", { file_ids: [selectedTarget.fileId], action })).catch(() => {});
    } catch (reason) {
      if (mounted.current && transferContext.current === context) { setMessage(""); setClipError(`传输失败：${String(reason)}`); }
    } finally {
      cancelTransfer.current = undefined;
      transferPending.current = false;
      if (mounted.current) setTransferring(false);
    }
  };
  const beginTransfer = (event: DragEvent) => { event.preventDefault(); endGesture(); if (ready) void transfer(false); };
  const toggleReverse = () => {
    pausePlayback();
    endGesture();
    playbackTarget.current = "main";
    setReverseSource(reverse ? "" : sourceKey);
    setClip(null); setPreparation(null); setMessage(""); setClipError("");
    if (audioRef.current) audioRef.current.currentTime = selection?.start ?? 0;
    setPosition(selection?.start ?? 0);
  };
  const zoom = () => {
    if (selection) setView(selection);
    else { const half = span / 4; const start = Math.max(0, Math.min(preview.duration - span / 2, position.current - half)); setView({ start, end: start + span / 2 }); }
  };
  const visibleStart = Math.max(0, Math.min(100, percent(selection?.start ?? 0)));
  const visibleEnd = Math.max(0, Math.min(100, percent(selection?.end ?? 0)));
  const error = previewError || regionPreview.error || prepareError || clipError;
  const sourceBlock = !active && !placeholder ? "播放器未激活" : !sourceMatches ? "预览与当前素材不匹配，请重新选择素材" : file.available === false && !placeholder ? "源文件不可用，请重新选择素材" : "";
  const rangeBlock = invalidBoundary ? "选区边界无效，请调整入点和出点" : gesturing ? "正在调整选区，松开后准备片段" : "";
  const clipBlock = sourceBlock || rangeBlock || (!playRange ? "请先拖动波形或输入入点、出点建立选区" : !preview.sourceIdentity ? "请重新选择素材以获取源文件校验信息"
    : !ready ? prepareError || (!api.request ? "当前环境不支持准备裁剪片段" : "正在准备原始音质裁剪片段…") : "");
  const regionBlock = fastRegion ? sourceBlock || rangeBlock || regionPreview.error || (!regionPlayable ? "正在读取本地预览选区；播放会自动接续，无需等待 DAW 裁剪" : "")
    : clipBlock || (!clip?.value.previewPath ? "选区试听音频不可用；已就绪的裁剪片段仍可复制或拖出" : "");
  const playbackBlock = sourceBlock || rangeBlock || (playRange ? regionBlock : !preview.path ? "正在准备试听音频，请稍候" : "");
  const clipTransferBlock = clipBlock || (transferring ? "正在等待原生传输结果…" : !api.transferClip ? "当前环境不支持原生片段传输" : "");
  const fileTransferBlock = sourceBlock || (reverse ? "关闭反向后才能拖出原文件" : "") || (invalidBoundary ? rangeBlock : "") || (transferring ? "正在等待原生传输结果…" : !api.transferFiles ? "当前环境不支持原生文件传输" : "");
  const status = placeholder ? loadingMessage : transferring ? "正在等待原生传输结果…" : sourceBlock || rangeBlock || (waitingForRegion ? "正在读取选区试听；再次按 Space 取消等待" : "")
    || (playRange && !ready ? regionPlayable ? "可试听；正在准备 DAW 片段" : reverse && !prepareError ? "正在准备反向片段…" : clipBlock : "") || message || loadingMessage;

  return <div className="waveform-player">
    <div className="waveform-ruler">{!placeholder ? <><span>{view.start.toFixed(3)} s</span><span>{hasChannelPeaks ? `${preview.channels} CH · ${preview.sampleRate ?? "?"} Hz` : "旧版波形 · 声道未知"}</span><span>{view.end.toFixed(3)} s</span></> : null}</div>
    <div className="waveform-channel-scroll" aria-label="声道波形滚动区域">
    {placeholder ? <div className="waveform-placeholder" aria-hidden="true" /> : <div className="selection-waveform" tabIndex={0} aria-label="音频波形" title="单击定位；拖动框选；拖动边缘调整，Alt 拖动平移选区。" data-single-channel={geometry.paths.length === 1} data-transfer-pending={transferring} onPointerDown={pointerDown} onPointerMove={pointerMove} onPointerUp={pointerUp} onPointerCancel={endGesture} onLostPointerCapture={endGesture}>
      <WaveformChannels geometry={geometry} viewBox={`${view.start / preview.duration * 600} 0 ${span / preview.duration * 600} 60`} />
      {selection && visibleEnd > visibleStart ? <div className="waveform-selection" style={{ left: `${visibleStart}%`, width: `${visibleEnd - visibleStart}%` }}>
        <div className="waveform-drag-region" data-clip-drag="true" draggable={false} title="直接拖到 DAW；Alt 拖动平移选区" />
        <button type="button" className="range-handle range-handle--start" data-handle="start" aria-label="拖动选区起点" />
        <button type="button" className="range-handle range-handle--end" data-handle="end" aria-label="拖动选区终点" />
      </div> : null}
      <div className="waveform-playhead" ref={playheadRef} />
    </div>}
    </div>
    <div className="waveform-controls">{!placeholder ? <>
      <button type="button" className="waveform-transport" aria-label={playing || waitingForRegion ? "暂停" : "播放"} disabled={!playing && !waitingForRegion && !canStartPlayback && !canQueueRegion} title={waitingForRegion ? "正在准备选区试听；再次按 Space 取消等待" : playing ? "暂停试听；Space 播放 / 暂停" : playbackBlock || (selection ? "从选区起点播放，到出点停止；Space 播放 / 暂停" : "从当前位置播放；Space 播放 / 暂停")} onClick={togglePlayback}>{playing || waitingForRegion ? "Ⅱ" : "▶"}</button>
      <span className="waveform-time" aria-label="播放时间" ref={timeRef} />
      <label>音量 <input aria-label="音量" type="range" min="0" max="1" step="0.01" value={volume} onChange={(event) => {
        const value = Number(event.target.value); setVolume(value); onVolumeChange?.(value);
        if (audioRef.current) audioRef.current.volume = value;
        if (regionRef.current) regionRef.current.volume = value;
      }} /></label>
      <label>入点 <input aria-label="选区起点（秒）" type="number" min="0" max={preview.duration} step="0.001" value={draftStart} onChange={(event) => editBoundary("start", event.target.value)} /></label>
      <label>出点 <input aria-label="选区终点（秒）" type="number" min="0" max={preview.duration} step="0.001" value={draftEnd} onChange={(event) => editBoundary("end", event.target.value)} /></label>
      {selection ? <span>{`选区 ${(selection.end - selection.start).toFixed(3)} s`}</span> : null}
      <button type="button" disabled={!selection || !regionPlayable && !canQueueRegion} title={!selection ? "请先选择选区" : regionBlock || "每次从选区起点播放；仅勾选循环后重复"} onClick={() => { void playRegion(); }}>播放选区</button>
      <button type="button" title="停止试听并回到选区起点；无选区时回到文件开头" onClick={() => { pausePlayback(() => { if (regionRef.current) regionRef.current.currentTime = 0; seek(selection?.start ?? 0); }); }}>停止</button>
      <label title="单击或 Enter 切换循环；Space 只播放 / 暂停"><input type="checkbox" checked={loop} onChange={(event) => setLoop(event.target.checked)} onKeyDown={(event) => {
        if (event.key === "Enter" && !event.repeat && !event.nativeEvent.isComposing && !event.ctrlKey && !event.altKey && !event.shiftKey && !event.metaKey) { event.preventDefault(); setLoop((value) => !value); }
      }} />循环选区</label>
      <button type="button" disabled={span < .01} title={span < .01 ? "已达到最小缩放范围" : selection ? "将选区适配到完整波形视图" : "围绕播放位置放大两倍"} onClick={zoom}>放大选区</button>
      <button type="button" aria-pressed={reverse} disabled={!sourceAvailable || !preview.sourceIdentity || !api.request || invalidBoundary || gesturing || transferring} title={selection ? "反向处理当前选区" : "反向处理整条音效"} onClick={toggleReverse}>反向</button>
      <button type="button" title="恢复全文件波形视图，不清除选区" onClick={() => setView({ start: 0, end: preview.duration })}>显示全波形</button>
      <button type="button" title="清除选区并停止试听；Space 不清除选区" onClick={() => { select(null); setDraftStart("0"); setDraftEnd(String(preview.duration)); }}>清除选区</button>
      <button type="button" disabled={!canTransferClip} draggable={canTransferClip} onDragStart={beginTransfer} title={clipTransferBlock || "按住拖动，不是点击；DAW 引用期间请保留导出的片段文件"}>{reverse ? "拖动反向片段到 DAW" : "拖动选区到 DAW"}</button>
      <button type="button" disabled={!canTransferFile} draggable={canTransferFile} onDragStart={(event) => { event.preventDefault(); endGesture(); if (canTransferFile) void transfer(false, { fileId: file.id }); }} title={fileTransferBlock || "按住并拖动原文件，不是点击发送"}>拖动原文件到 DAW</button>
      <button type="button" disabled={!canTransferClip} title={clipTransferBlock || "将片段复制到系统剪贴板，不修改源文件"} onClick={() => { void transfer(true); }}>{reverse ? "复制反向片段" : "复制裁剪片段"}</button>
      {prepareError ? <button type="button" disabled={!sourceAvailable || gesturing || transferring} title={sourceBlock || rangeBlock || (transferring ? "正在等待原生传输结果…" : "重新准备当前选区，不播放或传输")} onClick={() => { endGesture(); setMessage(""); setClipError(""); setPrepareAttempt((attempt) => attempt + 1); }}>重试准备片段</button> : null}
      {regionPreview.error ? <button type="button" disabled={!auditionAllowed} onClick={regionPreview.retry}>重试选区试听</button> : null}
    </> : null}</div>
    {!placeholder ? <><audio key={sourceKey} ref={audioRef} aria-label="音频预览" crossOrigin="anonymous" preload="auto" src={sourceMatches && preview.path ? api.toAssetUrl(preview.path) : undefined} onPlaying={(event) => {
      if (playIntent.current?.element === event.currentTarget && playIntent.current.epoch === playbackSequence.current) audioEnvelope.fadeIn(event.currentTarget, mainGain.current);
    }} onCanPlay={() => { if (!playable) return; readySource.current = sourceKey; tryAutoplay(); }} onPlay={(event) => {
      if (!canStartPlayback || playRange || playIntent.current?.element !== event.currentTarget || playIntent.current.epoch !== playbackSequence.current) { event.currentTarget.pause(); return; }
      regionRef.current?.pause(); setPlayingRegion(false); setPlaying(true);
    }} onPause={(event) => { if (playbackTarget.current === "main" && event.currentTarget.paused) setPlaying(false); }} onEnded={(event) => { if (playbackTarget.current === "main" && (event.currentTarget.paused || event.currentTarget.currentTime >= preview.duration)) { setPlaying(false); playIntent.current = null; } }} onTimeUpdate={updatePlayback} />
    <audio key={`region:${sourceKey}`} ref={regionRef} aria-label="选区音频预览" crossOrigin="anonymous" preload="auto" src={regionPath ? api.toAssetUrl(regionPath) : undefined} loop={Boolean(selection) && loop} onPlaying={(event) => {
      if (playIntent.current?.element === event.currentTarget && playIntent.current.epoch === playbackSequence.current) audioEnvelope.fadeIn(event.currentTarget);
    }} onPlay={(event) => {
      if (!regionPlayable || playIntent.current?.element !== event.currentTarget || playIntent.current.epoch !== playbackSequence.current) event.currentTarget.pause();
    }} onPause={(event) => { if (playbackTarget.current === "region" && event.currentTarget.paused) setPlaying(false); }} onTimeUpdate={() => { if (playingRegion && playRange && regionRef.current) syncPosition(); }} onEnded={(event) => {
      if (!event.currentTarget.paused || playbackTarget.current !== "region" || playIntent.current?.element !== event.currentTarget || playIntent.current.epoch !== playbackSequence.current) return;
      setPlaying(false); playIntent.current = null; setPlayingRegion(false); if (playRange) setPosition(playRange.end);
    }} /></> : null}
    <div className="waveform-feedback">
      {error ? <p className="waveform-error" role="alert" title={error}>{error}</p> : <p className="waveform-status" role="status" title={status || undefined}>{status}</p>}
    </div>
  </div>;
}

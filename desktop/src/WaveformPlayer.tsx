import { useEffect, useMemo, useRef, useState, type DragEvent, type PointerEvent, type RefObject } from "react";
import type { AudioFileRecord } from "./contracts";
import type { DesktopApi } from "./lib/backend";
import { acceptedTransferAction, transferOutcomeMessage } from "./transfer-model";
import { WaveformChannels, waveformGeometry } from "./waveform-geometry";
import { useWaveformClock } from "./use-waveform-clock";
import { useRegionPreview } from "./use-region-preview";
import { PreviewAudioEnvelope } from "./preview-audio-envelope";
import { auditionLevelGain } from "./audition-level";
import { nextAudibleTime, quietRegions, transformParams, type AuditionChannel } from "./audition-ranges";
import WaveformToolIcon from "./WaveformToolIcon";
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
interface Clip { token: string; path: string; duration: number; sampleRate: number; channels: number; previewPath?: string; reversed?: boolean; pitchSemitones?: number; channel?: AuditionChannel }
type ClipPreparation = { status: "pending"; result: Promise<Clip | undefined> } | { status: "ready"; clip: Clip } | { status: "error"; error: string };
const defaultEffects = { pitch: 0, channel: "all" as AuditionChannel, skipQuiet: false, threshold: -50 };
interface TransferTarget { fileId: number; token?: string; prepare?: true }
interface Gesture {
  anchor: number;
  clientX: number;
  clientY: number;
  pointerId: number;
  element: HTMLElement;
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
  const [effects, setEffects] = useState({ source: "", ...defaultEffects });
  const [pitchDraft, setPitchDraft] = useState("0");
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
  const [, refreshClips] = useState(0);
  const preparedClips = useRef({ source: "", api, entries: new Map<string, ClipPreparation>() });
  const [message, setMessage] = useState("");
  const [clipError, setClipError] = useState("");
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
  const clipCache = preparedClips.current;
  const reverse = reverseSource === sourceKey;
  const { pitch, channel: requestedChannel, skipQuiet, threshold } = effects.source === sourceKey ? effects : defaultEffects;
  const channel = preview.channels === 2 ? requestedChannel : "all";
  const explicitPreparation = pitch !== 0 || channel !== "all";
  const transformed = reverse || explicitPreparation;
  const clipRange = selection ?? (transformed ? { start: 0, end: preview.duration } : null);
  const playRange = clipRange ?? (skipQuiet ? { start: 0, end: preview.duration } : null);
  const wholeFileRouted = Boolean(playRange && !selection);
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
  const transform = JSON.stringify([reverse, pitch, channel]);
  const selectionKey = clipRange ? JSON.stringify([sourceKey, clipRange.start, clipRange.end, transform]) : "";
  const auditionKey = playRange ? JSON.stringify([sourceKey, playRange.start, playRange.end, transform, skipQuiet ? threshold : null]) : "";
  useEffect(() => () => cancelTransfer.current?.(), [api, sourceKey, selectionKey, active]);
  const span = Math.max(.001, view.end - view.start);
  const percent = (time: number) => (time - view.start) / span * 100;
  const validRange = (range: Range) => Number.isFinite(range.start) && Number.isFinite(range.end) && range.start >= 0 && range.end <= preview.duration + .000001 && range.end > range.start;
  const invalidBoundary = draftStart === "" || draftEnd === "" || !validRange({ start: Number(draftStart), end: Number(draftEnd) });
  const preparation = clipCache.entries.get(selectionKey);
  const clip = preparation?.status === "ready" ? preparation.clip : undefined;
  const clipReady = Boolean(sourceMatches && preview.sourceIdentity && clipRange && validRange(clipRange) && clip && !invalidBoundary);
  const ready = clipReady && !gesturing;
  const prepareError = preparation?.status === "error" ? preparation.error : "";
  const canPrepareClip = Boolean(clipRange && validRange(clipRange) && !gesturing && !invalidBoundary && api.request && sourceAvailable && preview.sourceIdentity);
  const auditionAvailable = sourceAvailable && Boolean(playRange && validRange(playRange)) && !invalidBoundary;
  const auditionAllowed = auditionAvailable && !gesturing;
  const regionRoute = useRef({ key: auditionKey, api, fast: false });
  if (regionRoute.current.key !== auditionKey || regionRoute.current.api !== api) {
    regionRoute.current = { key: auditionKey, api, fast: Boolean(api.scheduledRequest && preview.path && preview.sourceIdentity) };
  } else if (!regionRoute.current.fast && auditionAllowed && api.scheduledRequest && preview.path && preview.sourceIdentity
    && playbackTarget.current === "main" && !playing && !pendingRegion.current && !playIntent.current && !audition.current.pending
    && (explicitPreparation || !(ready && clip?.previewPath))) {
    regionRoute.current.fast = true;
  }
  const fastRegion = regionRoute.current.fast;
  // A click starts a pointer gesture before it seeks. Keep the whole-file proxy loaded until the range actually changes.
  const regionPreview = useRegionPreview(api, auditionKey, fastRegion && auditionAvailable && (wholeFileRouted || !gesturing), file.id, preview.sourceIdentity, playRange, reverse, pitch, channel, skipQuiet ? threshold : undefined);
  const regionPath = fastRegion ? regionPreview.value?.previewPath : !explicitPreparation && clipReady && (wholeFileRouted || !gesturing) ? clip?.previewPath : undefined;
  const activeRanges = skipQuiet ? regionPreview.value?.activeRanges : undefined;
  const quiet = useMemo(() => activeRanges ? quietRegions(activeRanges, regionPreview.value!.duration) : [], [activeRanges, regionPreview.value?.duration]);
  const allQuiet = activeRanges?.length === 0;
  const regionPlayable = auditionAllowed && Boolean(regionPath) && !allQuiet;
  const canQueueRegion = fastRegion && auditionAllowed && !regionPreview.value && !regionPreview.error;
  const canStartPlayback = !invalidBoundary && !gesturing && (playRange ? regionPlayable : playable);
  const canTransferClip = ready && sourceAvailable && !transferring && Boolean(api.transferClip);
  const canDragUnprepared = explicitPreparation && canPrepareClip && !transferring && Boolean(api.transferClip);
  const canTransferFile = sourceAvailable && !reverse && !transferring && !invalidBoundary && Boolean(api.transferFiles);
  const { position, playheadRef, timeRef, setPosition, syncPosition } = useWaveformClock({ audioRef, regionRef, playbackTarget, sourceKey, lifetime: api,
    duration: preview.duration, selection: playRange, view, running: playing && sourceAvailable, onPlaybackFrame: activeRanges ? advanceAudiblePosition : undefined });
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
    const cancelOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape" && drag.current?.kind === "transfer") endGesture();
    };
    window.addEventListener("blur", cancelGesture);
    window.addEventListener("keydown", cancelOnEscape, true);
    return () => {
      mounted.current = false; playbackSequence.current++; playIntent.current = null; drag.current = null;
      main?.pause(); region?.pause(); window.removeEventListener("blur", cancelGesture);
      window.removeEventListener("keydown", cancelOnEscape, true);
    };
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
    setSelection(null); setReverseSource(""); setEffects({ source: sourceKey, ...defaultEffects }); setPitchDraft("0");
    setMessage(""); setClipError("");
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

  const prepareClip = async () => {
    if (!canPrepareClip || !clipRange || !mounted.current || preparedClips.current !== clipCache) return;
    const { entries } = clipCache;
    const existing = entries.get(selectionKey);
    if (existing?.status === "ready") return existing.clip;
    if (existing?.status === "pending") return existing.result;
    const result = Promise.resolve().then(async () => {
      let completed: Exclude<ClipPreparation, { status: "pending" }>;
      try {
        const value = await api.request!<Clip>("prepare_clip", { file_id: file.id, start: clipRange.start, end: clipRange.end, source_identity: preview.sourceIdentity,
          ...transformParams(reverse, pitch, channel) });
        if (!value?.token || (value.reversed === true) !== reverse) throw new Error("片段未返回有效令牌或播放方向不匹配，请重试");
        if ((value.pitchSemitones ?? 0) !== pitch || (value.channel ?? "all") !== channel || (channel !== "all" && value.channels !== 1))
          throw new Error("片段音高或声道不匹配，请重试");
        completed = { status: "ready", clip: value };
      } catch (reason) {
        completed = { status: "error", error: String(reason) };
      }
      if (!mounted.current || preparedClips.current !== clipCache) return undefined;
      entries.delete(selectionKey);
      entries.set(selectionKey, completed);
      // Keep in-flight and currently selected entries so revisiting them cannot allocate another clip.
      for (const [key, entry] of entries) {
        if (entries.size <= 8) break;
        if (entry.status !== "pending" && key !== transferContext.current.selectionKey) entries.delete(key);
      }
      refreshClips((revision) => revision + 1);
      return completed.status === "ready" ? completed.clip : undefined;
    });
    entries.set(selectionKey, { status: "pending", result });
    refreshClips((revision) => revision + 1);
    return result;
  };

  useEffect(() => {
    if (explicitPreparation || !canPrepareClip || preparation) return;
    const timer = setTimeout(() => { void prepareClip(); }, 300);
    return () => clearTimeout(timer);
  }, [explicitPreparation, canPrepareClip, selectionKey, clipCache, preparation]);

  const seek = (time: number) => {
    const value = Math.max(0, Math.min(preview.duration, time));
    if (wholeFileRouted && playbackTarget.current === "region" && regionRef.current) {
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

  const pointerTime = (event: PointerEvent<HTMLElement>) => {
    const bounds = event.currentTarget.getBoundingClientRect();
    return Math.max(view.start, Math.min(view.end, view.start + (event.clientX - bounds.left) / Math.max(1, bounds.width) * span));
  };
  const clipDragTarget = (): TransferTarget | undefined => canTransferClip && clip ? { fileId: file.id, token: clip.token }
    : canDragUnprepared ? { fileId: file.id, prepare: true } : undefined;
  const captureTransfer = (event: PointerEvent<HTMLElement>, time: number, target?: TransferTarget, requiresCtrl = false) => {
    drag.current = { anchor: time, clientX: event.clientX, clientY: event.clientY, pointerId: event.pointerId, element: event.currentTarget, range: selection,
      kind: target ? "transfer" : "blocked", sourceKey, selectionKey, target, requiresCtrl };
    event.currentTarget.setPointerCapture(event.pointerId);
    setMessage(target ? "按住左键继续拖动以开始传输" : transferPending.current || explicitPreparation ? "" : "当前内容尚未就绪；就绪后请重新拖动选区");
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
        : clipRange ? clipDragTarget()
        : api.transferFiles ? { fileId: file.id } : undefined;
      captureTransfer(event, time, target, event.ctrlKey);
      return;
    }
    if (!active || !sourceMatches) return;
    const kind = handle === "start" || handle === "end" ? handle : "create";
    event.currentTarget.setPointerCapture(event.pointerId);
    drag.current = { anchor: pointerTime(event), clientX: event.clientX, clientY: event.clientY, pointerId: event.pointerId, element: event.currentTarget, range: selection, kind: event.altKey && selection ? "move" : kind, sourceKey, selectionKey };
    setGesturing(true);
  };
  const pointerMove = (event: PointerEvent<HTMLElement>) => {
    const current = drag.current;
    if (!current || current.pointerId !== event.pointerId) return;
    if (!(event.buttons & 1) || current.sourceKey !== sourceKey || !active) { endGesture(); return; }
    if (current.kind === "blocked") return;
    if (current.kind === "transfer") {
      if (current.selectionKey !== selectionKey || current.requiresCtrl && !event.ctrlKey) { endGesture(); return; }
      if (Math.hypot(event.clientX - current.clientX, event.clientY - current.clientY) < 4) return;
      const target = current.target;
      if (target?.prepare) {
        if (current.moved) return;
        current.moved = true;
        setMessage("正在准备拖出片段…");
        const context = transferContext.current;
        void prepareClip().then((prepared) => {
          // Pointer capture keeps a release outside the player visible until the native handoff.
          if (drag.current !== current || transferContext.current !== context) return;
          endGesture();
          if (prepared) void transfer(false, { fileId: target.fileId, token: prepared.token });
        });
        return;
      }
      endGesture();
      if (target && (!target.token || ready && clip?.token === target.token)) void transfer(false, target);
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
  function advanceAudiblePosition() {
    const audio = regionRef.current;
    if (!playRange || !activeRanges?.length || !audio || audio.paused || playbackTarget.current !== "region" || playIntent.current?.element !== audio) return;
    const next = nextAudibleTime(activeRanges, audio.currentTime);
    if (next !== null) {
      if (next !== audio.currentTime) audio.currentTime = next;
      return;
    }
    if (selection && loop) { audio.currentTime = activeRanges[0][0]; return; }
    const end = activeRanges[activeRanges.length - 1][1];
    playIntent.current = null;
    playbackSequence.current++;
    audioEnvelope.stop(audio);
    audio.currentTime = end;
    setPosition(playRange.start + end);
    setPlaying(false);
    setPlayingRegion(false);
  }

  const startPlayback = async (element: HTMLAudioElement, target: "main" | "region", restart: boolean) => {
    if (!mounted.current || !canStartPlayback || target === "main" && playRange || target === "region" && !regionPlayable) return;
    const initialSeek = target === "region" && wholeFileRouted && playbackTarget.current !== "region" ? position.current : null;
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
        if (target === "region" && activeRanges?.length) {
          element.currentTime = nextAudibleTime(activeRanges, element.currentTime) ?? activeRanges[0][0];
        }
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
      if (canQueueRegion) { pendingRegion.current = auditionKey; setWaitingForRegion(true); }
      return;
    }
    return startPlayback(region, "region", !wholeFileRouted);
  };
  useEffect(() => {
    if (pendingRegion.current !== auditionKey) return;
    if (regionPreview.error || allQuiet) { pendingRegion.current = ""; setWaitingForRegion(false); }
    else if (regionPlayable) void playRegion();
  }, [auditionKey, regionPlayable, regionPreview.error, allQuiet]);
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
    const selectedTarget = target ?? (ready && clip ? { fileId: file.id, token: clip.token } : undefined);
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
  const beginTransfer = (event: DragEvent) => { event.preventDefault(); endGesture(); if (canTransferClip) void transfer(false); };
  const resetForEffects = () => {
    pausePlayback();
    endGesture();
    playbackTarget.current = "main";
    setMessage(""); setClipError("");
    if (audioRef.current) audioRef.current.currentTime = selection?.start ?? 0;
    setPosition(selection?.start ?? 0);
  };
  const toggleReverse = () => { resetForEffects(); setReverseSource(reverse ? "" : sourceKey); };
  const changeEffects = (changes: Partial<typeof defaultEffects>) => {
    resetForEffects();
    setEffects((current) => ({ ...(current.source === sourceKey ? current : { source: sourceKey, ...defaultEffects }), ...changes }));
  };
  const editPitch = (value: string) => {
    setPitchDraft(value);
    const semitones = Number(value);
    if (value !== "" && Number.isInteger(semitones) && semitones >= -12 && semitones <= 12 && semitones !== pitch) changeEffects({ pitch: semitones });
  };
  const zoom = () => {
    if (selection) setView(selection);
    else { const half = span / 4; const start = Math.max(0, Math.min(preview.duration - span / 2, position.current - half)); setView({ start, end: start + span / 2 }); }
  };
  const visibleStart = Math.max(0, Math.min(100, percent(selection?.start ?? 0)));
  const visibleEnd = Math.max(0, Math.min(100, percent(selection?.end ?? 0)));
  const error = previewError || regionPreview.error || prepareError || clipError;
  const sourceBlock = !active && !placeholder ? "播放器未激活" : !sourceMatches ? "预览与当前素材不匹配，请重新选择素材" : file.available === false && !placeholder ? "源文件不可用，请重新选择素材" : "";
  const rangeBlock = invalidBoundary ? "选区边界无效，请调整入点和出点" : gesturing ? explicitPreparation ? "正在调整选区" : "正在调整选区，松开后准备片段" : "";
  const nativeClipBlock = transferring ? "正在等待原生传输结果…" : !api.transferClip ? "当前环境不支持原生片段传输" : "";
  const clipBlock = sourceBlock || rangeBlock || (!clipRange ? "请先拖动波形或输入入点、出点建立选区" : !preview.sourceIdentity ? "请重新选择素材以获取源文件校验信息"
    : !ready ? prepareError || (!api.request ? "当前环境不支持准备裁剪片段" : explicitPreparation ? nativeClipBlock
      || (preparation?.status === "pending" ? "正在准备拖出…" : "处理片段未准备") : "正在准备原始音质裁剪片段…") : "");
  const regionBlock = fastRegion ? sourceBlock || rangeBlock || regionPreview.error || (allQuiet ? "未检测到有声区" : !regionPlayable ? "正在读取本地预览选区；播放会自动接续，无需等待 DAW 裁剪" : "")
    : explicitPreparation ? sourceBlock || rangeBlock || (!preview.path ? "正在准备试听音频，请稍候" : "选区试听音频不可用")
    : clipBlock || (!clip?.previewPath ? "选区试听音频不可用；已就绪的裁剪片段仍可复制或拖出" : "");
  const playbackBlock = sourceBlock || rangeBlock || (playRange ? regionBlock : !preview.path ? "正在准备试听音频，请稍候" : "");
  const clipTransferBlock = clipBlock || nativeClipBlock;
  const fileTransferBlock = sourceBlock || (reverse ? "关闭反向后才能拖出原文件" : "") || (invalidBoundary ? rangeBlock : "") || (transferring ? "正在等待原生传输结果…" : !api.transferFiles ? "当前环境不支持原生文件传输" : "");
  const status = placeholder ? loadingMessage : transferring ? "正在等待原生传输结果…" : sourceBlock || rangeBlock || (waitingForRegion ? "正在读取选区试听；再次按 Space 取消等待" : "")
    || (allQuiet ? "未检测到有声区" : "") || (explicitPreparation ? message || clipTransferBlock || "处理片段已就绪"
      : (clipRange && !ready ? regionPlayable ? "准备拖出片段…" : reverse && !prepareError ? "准备反向片段…" : clipBlock : "") || message || loadingMessage);
  const needsExplicitPreparation = explicitPreparation && !clip;
  const canPrepareForDrag = needsExplicitPreparation && canPrepareClip && !nativeClipBlock && preparation?.status !== "pending";
  const canEditEffects = Boolean(sourceAvailable && preview.sourceIdentity && api.request && !invalidBoundary && !gesturing && !transferring);

  return <div className="waveform-player">
    <div className="waveform-ruler">{!placeholder ? <><span>{view.start.toFixed(3)} s</span><span>{hasChannelPeaks ? `${preview.channels} CH · ${preview.sampleRate ?? "?"} Hz` : "旧版波形 · 声道未知"}</span><span>{view.end.toFixed(3)} s</span></> : null}</div>
    <div className="waveform-channel-scroll" aria-label="声道波形滚动区域">
    {placeholder ? <div className="waveform-placeholder" aria-hidden="true" /> : <div className="selection-waveform" tabIndex={0} aria-label="音频波形" title="单击定位；拖动框选；拖动边缘调整，Alt 拖动平移选区。" data-single-channel={geometry.paths.length === 1}
      data-compact-channels={geometry.paths.length > 2 && geometry.paths.length <= 4} data-solo={channel} data-transfer-pending={transferring} onPointerDown={pointerDown} onPointerMove={pointerMove} onPointerUp={pointerUp} onPointerCancel={endGesture} onLostPointerCapture={endGesture}>
      <WaveformChannels geometry={geometry} viewBox={`${view.start / preview.duration * 600} 0 ${span / preview.duration * 600} 60`} />
      {playRange && quiet.filter(([start, end]) => playRange.start + end > view.start && playRange.start + start < view.end).slice(0, 240).map(([start, end]) => {
        const left = Math.max(0, percent(playRange.start + start));
        const width = Math.min(100, percent(playRange.start + end)) - left;
        return <div className="waveform-quiet-region" aria-hidden="true" key={start} style={{ left: `${left}%`, width: `${width}%` }} />;
      })}
      {selection && visibleEnd > visibleStart ? <div className="waveform-selection" style={{ left: `${visibleStart}%`, width: `${visibleEnd - visibleStart}%` }}>
        <div className="waveform-drag-region" data-clip-drag="true" draggable={false}
          title={explicitPreparation && !canDragUnprepared && clipTransferBlock ? clipTransferBlock : "直接拖到 DAW；Alt 拖动平移选区"} />
        <button type="button" className="range-handle range-handle--start" data-handle="start" aria-label="拖动选区起点" />
        <button type="button" className="range-handle range-handle--end" data-handle="end" aria-label="拖动选区终点" />
      </div> : null}
      <div className="waveform-playhead" ref={playheadRef} />
    </div>}
    </div>
    <div className="waveform-controls waveform-effects">{!placeholder ? <>
      <label>Pitch <input className="waveform-pitch" aria-label="Pitch（半音）" title="半音" type="number" min="-12" max="12" step="1"
        disabled={!canEditEffects} value={pitchDraft} onChange={(event) => editPitch(event.target.value)} onBlur={() => setPitchDraft(String(pitch))} /></label>
      <button type="button" className="waveform-tool" aria-label="重置音高" title="重置音高" disabled={!canEditEffects || pitch === 0} onClick={() => editPitch("0")}><WaveformToolIcon icon="reset" /></button>
      {preview.channels === 2 ? <div className="waveform-stereo" role="group" aria-label="试听与导出声道">
        {([["all", "立体声", "LR"], ["left", "左声道", "L"], ["right", "右声道", "R"]] as const).map(([value, label, glyph]) =>
          <button type="button" key={value} aria-label={label} title={label} aria-pressed={channel === value} disabled={!canEditEffects}
            onClick={() => { if (channel !== value) changeEffects({ channel: value }); }}>{glyph}</button>)}
      </div> : null}
      <button type="button" className="waveform-audible-mode" aria-pressed={skipQuiet} disabled={!canEditEffects || !api.scheduledRequest || !preview.path} title="仅试听跳过空白，不修改拖出的片段"
        onClick={() => changeEffects({ skipQuiet: !skipQuiet })}>有声区</button>
      {skipQuiet ? <label className="waveform-threshold" title="有声区阈值">
        <input type="range" min="-75" max="-20" step="1" disabled={!canEditEffects} aria-label="有声区阈值" value={threshold}
          onChange={(event) => changeEffects({ threshold: Number(event.target.value) })} /><span>{threshold} dB</span>
      </label> : null}
    </> : null}</div>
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
      <button type="button" className="waveform-tool" aria-label="播放选区" disabled={!selection || !regionPlayable && !canQueueRegion} title={!selection ? "播放选区：请先选择选区" : regionBlock || "播放选区"} onClick={() => { void playRegion(); }}><WaveformToolIcon icon="regionPlay" /></button>
      <button type="button" className="waveform-tool" aria-label="停止" title="停止试听并回到选区起点；无选区时回到文件开头" onClick={() => { pausePlayback(() => { if (regionRef.current) regionRef.current.currentTime = 0; seek(selection?.start ?? 0); }); }}><WaveformToolIcon icon="stop" /></button>
      <label title="单击或 Enter 切换循环；Space 只播放 / 暂停"><input type="checkbox" checked={loop} onChange={(event) => setLoop(event.target.checked)} onKeyDown={(event) => {
        if (event.key === "Enter" && !event.repeat && !event.nativeEvent.isComposing && !event.ctrlKey && !event.altKey && !event.shiftKey && !event.metaKey) { event.preventDefault(); setLoop((value) => !value); }
      }} />循环选区</label>
      <button type="button" className="waveform-tool" aria-label="放大选区" disabled={span < .01} title={span < .01 ? "已达到最小缩放范围" : selection ? "放大选区" : "放大播放位置"} onClick={zoom}><WaveformToolIcon icon="zoom" /></button>
      <button type="button" aria-pressed={reverse} disabled={!sourceAvailable || !preview.sourceIdentity || !api.request || invalidBoundary || gesturing || transferring} title={selection ? "反向处理当前选区" : "反向处理整条音效"} onClick={toggleReverse}>反向</button>
      <button type="button" className="waveform-tool" aria-label="显示全波形" title="显示全波形，不清除选区" onClick={() => setView({ start: 0, end: preview.duration })}><WaveformToolIcon icon="fit" /></button>
      <button type="button" className="waveform-tool" aria-label="清除选区" title="清除选区并停止试听" onClick={() => { select(null); setDraftStart("0"); setDraftEnd(String(preview.duration)); }}><WaveformToolIcon icon="clear" /></button>
      <button type="button" disabled={!canTransferClip && !canDragUnprepared} draggable={canTransferClip} onDragStart={beginTransfer}
        data-direct-clip-drag={canDragUnprepared}
        onPointerDown={(event) => {
          if (!explicitPreparation || event.button !== 0 || transferPending.current) return;
          const target = clipDragTarget();
          if (!target) return;
          endGesture();
          event.preventDefault();
          captureTransfer(event, 0, target);
        }}
        onPointerMove={explicitPreparation ? pointerMove : undefined}
        onPointerUp={explicitPreparation ? endGesture : undefined}
        onPointerCancel={explicitPreparation ? endGesture : undefined}
        onLostPointerCapture={explicitPreparation ? endGesture : undefined}
        onClick={() => { if (canPrepareForDrag && !transferPending.current) { setMessage(""); setClipError(""); void prepareClip(); } }}
        aria-label={needsExplicitPreparation ? (prepareError ? "重试准备拖出" : preparation?.status === "pending" ? "正在准备拖出" : "准备拖出")
          : reverse ? "拖动反向片段到 DAW" : transformed ? "拖动处理片段到 DAW" : "拖动选区到 DAW"}
        title={canDragUnprepared && !clip ? "按住直接拖出；较长片段也可先点一下准备" : clipTransferBlock || "按住拖动，不是点击；DAW 引用期间请保留片段文件"}>
        {reverse ? "拖出反向" : transformed ? "拖出处理" : "拖出选区"}</button>
      <button type="button" disabled={!canTransferFile} draggable={canTransferFile} aria-label="拖动原文件到 DAW"
        onDragStart={(event) => { event.preventDefault(); endGesture(); if (canTransferFile) void transfer(false, { fileId: file.id }); }}
        title={fileTransferBlock || "拖出不含处理的原文件"}>拖出原音</button>
      <button type="button" className="waveform-tool" disabled={!canTransferClip} aria-label={reverse ? "复制反向片段" : "复制裁剪片段"}
        title={clipTransferBlock || "复制片段到系统剪贴板"} onClick={() => { void transfer(true); }}><WaveformToolIcon icon="copy" /></button>
      {prepareError && !explicitPreparation ? <button type="button" disabled={!canPrepareClip || transferring} title={sourceBlock || rangeBlock || (transferring ? "正在等待原生传输结果…" : "重新准备当前选区，不播放或传输")}
        onClick={() => { endGesture(); setMessage(""); setClipError(""); clipCache.entries.delete(selectionKey); refreshClips((revision) => revision + 1); }}>重试准备片段</button> : null}
      {regionPreview.error ? <button type="button" disabled={!auditionAllowed} onClick={regionPreview.retry}>重试选区试听</button> : null}
    </> : null}</div>
    {!placeholder ? <><audio key={sourceKey} ref={audioRef} aria-label="音频预览" crossOrigin="anonymous" preload="auto" src={sourceMatches && preview.path ? api.toAssetUrl(preview.path) : undefined} onPlaying={(event) => {
      if (playIntent.current?.element === event.currentTarget && playIntent.current.epoch === playbackSequence.current) audioEnvelope.fadeIn(event.currentTarget, mainGain.current);
    }} onCanPlay={() => { if (!playable) return; readySource.current = sourceKey; tryAutoplay(); }} onPlay={(event) => {
      if (!canStartPlayback || playRange || playIntent.current?.element !== event.currentTarget || playIntent.current.epoch !== playbackSequence.current) { event.currentTarget.pause(); return; }
      regionRef.current?.pause(); setPlayingRegion(false); setPlaying(true);
    }} onPause={(event) => { if (playbackTarget.current === "main" && event.currentTarget.paused) setPlaying(false); }} onEnded={(event) => { if (playbackTarget.current === "main" && (event.currentTarget.paused || event.currentTarget.currentTime >= preview.duration)) { setPlaying(false); playIntent.current = null; } }} onTimeUpdate={updatePlayback} />
    <audio key={`region:${sourceKey}`} ref={regionRef} aria-label="选区音频预览" crossOrigin="anonymous" preload="auto" src={regionPath ? api.toAssetUrl(regionPath) : undefined} loop={Boolean(selection) && loop && !skipQuiet} onPlaying={(event) => {
      if (playIntent.current?.element === event.currentTarget && playIntent.current.epoch === playbackSequence.current) audioEnvelope.fadeIn(event.currentTarget);
    }} onPlay={(event) => {
      if (!regionPlayable || playIntent.current?.element !== event.currentTarget || playIntent.current.epoch !== playbackSequence.current) event.currentTarget.pause();
    }} onPause={(event) => { if (playbackTarget.current === "region" && event.currentTarget.paused) setPlaying(false); }} onTimeUpdate={() => {
      if (playingRegion && playRange && regionRef.current) { advanceAudiblePosition(); syncPosition(); }
    }} onEnded={(event) => {
      if (!event.currentTarget.paused || playbackTarget.current !== "region" || playIntent.current?.element !== event.currentTarget || playIntent.current.epoch !== playbackSequence.current) return;
      if (activeRanges?.length && loop && selection) { void startPlayback(event.currentTarget, "region", true); return; }
      setPlaying(false); playIntent.current = null; setPlayingRegion(false); if (playRange) setPosition(playRange.end);
    }} /></> : null}
    <div className="waveform-feedback">
      {error ? <p className="waveform-error" role="alert" title={error}>{error}</p> : <p className="waveform-status" role="status" title={status || undefined}>{status}</p>}
    </div>
  </div>;
}

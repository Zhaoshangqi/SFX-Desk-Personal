import { useCallback, useLayoutEffect, useRef, type RefObject } from "react";

interface ClockOptions {
  audioRef: RefObject<HTMLAudioElement | null>;
  regionRef: RefObject<HTMLAudioElement | null>;
  playbackTarget: RefObject<"main" | "region">;
  sourceKey: string;
  lifetime: object;
  duration: number;
  selection: { start: number; end: number } | null;
  view: { start: number; end: number };
  running: boolean;
  onPlaybackFrame?: () => void;
}

export function useWaveformClock(options: ClockOptions) {
  const settings = useRef(options);
  const position = useRef(0);
  const playheadRef = useRef<HTMLDivElement>(null);
  const timeRef = useRef<HTMLSpanElement>(null);
  const lastTextUpdate = useRef(-Infinity);
  useLayoutEffect(() => { settings.current = options; });

  const paint = useCallback((time: number, forceText: boolean, timestamp = performance.now()) => {
    const { duration, view } = settings.current;
    const limit = Number.isFinite(duration) ? Math.max(0, duration) : 0;
    position.current = Number.isFinite(time) ? Math.max(0, Math.min(limit, time)) : 0;
    const percent = Math.max(0, Math.min(100, (position.current - view.start) / Math.max(.001, view.end - view.start) * 100));
    const transform = `translateX(${percent}%)`;
    if (playheadRef.current && playheadRef.current.style.transform !== transform) playheadRef.current.style.transform = transform;
    if (forceText || timestamp - lastTextUpdate.current >= 100) {
      const text = `${position.current.toFixed(3)} / ${limit.toFixed(3)} s`;
      if (timeRef.current && timeRef.current.textContent !== text) timeRef.current.textContent = text;
      lastTextUpdate.current = timestamp;
    }
  }, []);
  const readTime = useCallback(() => {
    const { audioRef, regionRef, playbackTarget, selection } = settings.current;
    if (playbackTarget.current === "region" && selection && regionRef.current) return Math.min(selection.end, selection.start + regionRef.current.currentTime);
    return audioRef.current?.currentTime ?? 0;
  }, []);
  const setPosition = useCallback((time: number) => paint(time, true), [paint]);
  const syncPosition = useCallback((time = readTime()) => {
    const { audioRef, regionRef, playbackTarget, running } = settings.current;
    const element = playbackTarget.current === "region" ? regionRef.current : audioRef.current;
    paint(time, !running || Boolean(element?.paused));
  }, [paint, readTime]);

  useLayoutEffect(() => { paint(0, true); }, [options.sourceKey, options.lifetime, paint]);
  useLayoutEffect(() => { paint(position.current, true); }, [options.view.start, options.view.end, options.duration, paint]);
  useLayoutEffect(() => {
    let disposed = false;
    let request: number | null = null;
    const cancel = () => { if (request !== null) cancelAnimationFrame(request); request = null; };
    const schedule = () => { if (!disposed && options.running && document.visibilityState !== "hidden" && request === null) request = requestAnimationFrame(tick); };
    const tick = (timestamp: number) => {
      request = null;
      if (disposed || document.visibilityState === "hidden") return;
      settings.current.onPlaybackFrame?.();
      paint(readTime(), false, timestamp);
      schedule();
    };
    const visibility = () => { cancel(); if (document.visibilityState !== "hidden") { paint(readTime(), true); schedule(); } };
    document.addEventListener("visibilitychange", visibility);
    if (!options.running) paint(readTime(), true);
    schedule();
    return () => { disposed = true; cancel(); document.removeEventListener("visibilitychange", visibility); };
  }, [options.sourceKey, options.lifetime, options.running, paint, readTime]);

  return { position, playheadRef, timeRef, setPosition, syncPosition };
}

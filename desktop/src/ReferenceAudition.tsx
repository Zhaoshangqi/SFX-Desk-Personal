import { useLayoutEffect, useRef, useState } from "react";
import type { DesktopApi } from "./lib/backend";
import type { ReferenceJob, ReferencePreview } from "./contracts";
import type { ScheduledRequest } from "./lib/request-scheduling";
import { referenceDeadline } from "./reference-lifetime";

type Props = { api: DesktopApi; job: ReferenceJob; stopSignal?: number; onPreviewPlay?: () => void; onCleanupError?: (reason: unknown) => void };
type PlaybackLease = { active: boolean };

function guardedPlayback(element: HTMLAudioElement, lease: PlaybackLease): Promise<void> {
  return element.play().then(() => { if (!lease.active) element.pause(); });
}

function validatePreview(value: ReferencePreview, job: ReferenceJob): ReferencePreview {
  if (!value || value.version !== 1 || value.jobId !== job.id || value.sourceSha256 !== job.reference?.sha256 || typeof value.path !== "string" || !/^[A-Za-z]:[\\/]/.test(value.path) || value.path.length > 32768 || value.sampleRate !== 48000 || value.channels !== 2 || !Number.isSafeInteger(value.frames) || value.frames <= 0 || value.frames > 3600 * 48000 || !Number.isFinite(value.durationSeconds) || value.durationSeconds <= 0 || value.durationSeconds > 3600 || Math.abs(value.frames / 48000 - value.durationSeconds) > 1 / 48000 || Math.abs(value.durationSeconds - job.reference.durationSeconds) > 1 / 48000 || value.previewPolicy !== "reference-first-stream-stereo-48000-pcm16-listening-ffmpeg-v1" || !Array.isArray(value.peaks) || !value.peaks.length || value.peaks.length > 600 || value.peaks.some((peak) => !Number.isFinite(peak) || peak < 0 || peak > 1)) {
    throw new Error("参考试听校验失败；已准备的参考向量仍可用于搜索");
  }
  return value;
}

export default function ReferenceAudition(props: Props) {
  const identity = `${props.job.id}:${props.job.reference?.sha256}`;
  const [owner, setOwner] = useState({ api: props.api, identity, generation: 0 });
  if (owner.api !== props.api || owner.identity !== identity) setOwner({ api: props.api, identity, generation: owner.generation + 1 });
  if (props.job.state !== "completed" || !props.job.reference) return null;
  return <AuditionLifetime key={owner.generation} {...props} />;
}

function AuditionLifetime({ api, job, stopSignal = 0, onPreviewPlay, onCleanupError }: Props) {
  const [preview, setPreview] = useState<ReferencePreview | null>(null);
  const [loading, setLoading] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [playPending, setPlayPending] = useState(false);
  const [position, setPosition] = useState(0);
  const [error, setError] = useState("");
  const audio = useRef<HTMLAudioElement>(null);
  const sequence = useRef(0);
  const mounted = useRef(false);
  const allowedPlay = useRef<number | null>(null);
  const announced = useRef(false);
  const operation = useRef<ScheduledRequest<ReferencePreview> | null>(null);
  const controller = useRef<AbortController | null>(null);
  const lastStop = useRef(stopSignal);
  const playback = useRef<PlaybackLease | null>(null);
  const owns = (epoch: number) => mounted.current && sequence.current === epoch;
  const reportCleanup = (reason: unknown) => {
    if (mounted.current) setError(`取消参考试听失败：${String(reason)}`);
    else if (onCleanupError) onCleanupError(reason);
    else console.error("Reference audition cleanup failed", reason);
  };
  const stop = () => {
    sequence.current++; allowedPlay.current = null; announced.current = false;
    if (playback.current) playback.current.active = false;
    playback.current = null;
    controller.current?.abort(); controller.current = null;
    audio.current?.pause();
    const pending = operation.current; operation.current = null;
    if (pending) {
      try { void referenceDeadline(pending.cancel()).catch(reportCleanup); } catch (reason) { reportCleanup(reason); }
    }
    if (mounted.current) { setPlaying(false); setPlayPending(false); setLoading(false); }
  };
  useLayoutEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; stop(); };
  }, []);
  useLayoutEffect(() => { if (lastStop.current !== stopSignal) { lastStop.current = stopSignal; stop(); } }, [stopSignal]);
  const prepare = async () => {
    if (loading || !api.scheduledRequest) return;
    stop();
    const epoch = sequence.current;
    const cancellation = new AbortController(); controller.current = cancellation;
    setLoading(true); setError("");
    try {
      const pending = api.scheduledRequest<ReferencePreview>("preview_external_reference", { job_id: job.id }, "reference_preview");
      operation.current = pending;
      const result = await referenceDeadline(pending, cancellation.signal);
      if (!owns(epoch)) return;
      operation.current = null;
      setPreview(validatePreview(result, job));
    } catch (reason) {
      if (owns(epoch)) {
        stop();
        setError(`参考试听不可用：${String(reason)}。参考向量仍可搜索。`);
      }
    } finally { if (owns(epoch)) setLoading(false); }
  };
  const play = async () => {
    const element = audio.current;
    if (!preview || !element || playPending) return;
    const epoch = ++sequence.current;
    const lease = { active: true }; playback.current = lease;
    const cancellation = new AbortController(); controller.current = cancellation;
    setPlayPending(true);
    allowedPlay.current = epoch; announced.current = false; setError("");
    try {
      await referenceDeadline(guardedPlayback(element, lease), cancellation.signal);
      if (!owns(epoch) || allowedPlay.current !== epoch) element.pause();
    } catch (reason) {
      lease.active = false;
      if (owns(epoch)) { allowedPlay.current = null; element.pause(); setPlaying(false); setError(`播放参考失败：${String(reason)}`); }
    } finally { if (owns(epoch)) setPlayPending(false); }
  };
  const began = () => {
    if (allowedPlay.current === null || !owns(allowedPlay.current)) { audio.current?.pause(); return; }
    setPlaying(true);
    if (!announced.current) { announced.current = true; onPreviewPlay?.(); }
  };
  return <section className="reference-audition" aria-label="参考试听">
    <p>48 kHz · 双声道 PCM16 试听副本，与单声道 CLAP 分析输入不同。</p>
    {!preview ? <button type="button" className="quiet-button" disabled={loading || !api.scheduledRequest} onClick={() => { void prepare(); }}>准备参考试听</button> : null}
    {!api.scheduledRequest ? <p>当前连接不支持独立试听调度。</p> : null}
    {loading ? <div role="status">正在准备参考试听…<button type="button" className="quiet-button" onClick={stop}>取消试听准备</button></div> : null}
    {preview ? <>
      <svg className="reference-waveform" aria-label="参考试听波形" viewBox="0 0 600 64" preserveAspectRatio="none"><path d={preview.peaks.map((peak, index) => `M${index / preview.peaks.length * 600},${32 - peak * 30}v${Math.max(1, peak * 60)}`).join(" ")} /></svg>
      <audio ref={audio} aria-label="参考音频试听" src={api.toAssetUrl(preview.path)} preload="none" onPlaying={began} onPlay={() => { if (allowedPlay.current === null) audio.current?.pause(); }} onTimeUpdate={() => setPosition(audio.current?.currentTime ?? 0)} onEnded={() => { allowedPlay.current = null; setPlaying(false); }} onError={() => { stop(); setError("参考试听解码或读取失败；参考向量仍可搜索。"); }} />
      <div className="reference-actions"><button type="button" className="quiet-button" disabled={playPending && !playing} onClick={() => { if (playing) stop(); else void play(); }}>{playing ? "暂停参考试听" : "播放参考试听"}</button><button type="button" className="quiet-button" onClick={() => { stop(); if (audio.current) audio.current.currentTime = 0; setPosition(0); }}>停止参考试听</button><span>{position.toFixed(2)} / {preview.durationSeconds.toFixed(2)} 秒</span></div>
      <input aria-label="参考试听进度" type="range" min="0" max={preview.durationSeconds} step="0.01" value={position} onChange={(event) => { const position = Number(event.target.value); if (audio.current) audio.current.currentTime = position; setPosition(position); }} />
    </> : null}
    {error ? <p role="alert">{error}</p> : null}
  </section>;
}

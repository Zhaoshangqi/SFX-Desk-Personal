import { useLayoutEffect, useRef, useState, type DragEvent, type KeyboardEvent } from "react";
import type { DesktopApi } from "./lib/backend";
import type { ExternalReference, ReferenceJob } from "./contracts";
import { selectReferenceFile, uploadReferenceFile } from "./reference-input";
import { referenceDeadline, referenceRetirement, terminalReference } from "./reference-lifetime";
import ReferenceAudition from "./ReferenceAudition";
import { LiquidGlassButton } from "./components/effects/LiquidGlassButton";

type ReferencePickerProps = { api: DesktopApi; onActivate: (reference: ExternalReference) => void; disabled?: boolean; stopSignal?: number; onPreviewPlay?: () => void };

function cleanupRetry(reason: AggregateError): () => Promise<void> {
  if ("retryCleanup" in reason && typeof reason.retryCleanup === "function") return reason.retryCleanup as () => Promise<void>;
  return async () => { throw reason; };
}

export default function ReferencePicker(props: ReferencePickerProps) {
  const [owner, setOwner] = useState({ api: props.api, generation: 0 });
  if (owner.api !== props.api) setOwner({ api: props.api, generation: owner.generation + 1 });
  return <ReferencePickerLifetime key={owner.generation} {...props} />;
}

function externalFiles(data: DataTransfer | null) {
  const types = Array.from(data?.types ?? []);
  return types.includes("Files") && !types.some((type) => type.startsWith("application/x-sfx-"));
}

function ReferencePickerLifetime(props: ReferencePickerProps) {
  const [open, setOpen] = useState(false);
  const [cleanupError, setCleanupError] = useState("");
  const trigger = useRef<HTMLButtonElement>(null);
  const mounted = useRef(false);
  useLayoutEffect(() => {
    mounted.current = true;
    const preventNavigation = (event: globalThis.DragEvent) => { if (externalFiles(event.dataTransfer)) event.preventDefault(); };
    window.addEventListener("dragover", preventNavigation);
    window.addEventListener("drop", preventNavigation);
    return () => { mounted.current = false; window.removeEventListener("dragover", preventNavigation); window.removeEventListener("drop", preventNavigation); };
  }, []);
  const reportCleanup = (reason: unknown) => {
    if (mounted.current) setCleanupError(`参考清理失败：${String(reason)}`);
    else console.error("Reference cleanup failed after disposal", reason);
  };
  if (!props.api.request) return null;
  return <div className="reference-entry">
    <LiquidGlassButton ref={trigger} size="toolbar" glyph="reference" title="外部音频找相似" aria-haspopup="dialog" aria-expanded={open} onClick={() => setOpen(true)} />
    {cleanupError ? <span role="alert">{cleanupError}</span> : null}
    <ReferenceDialog {...props} open={open} onClose={() => { setOpen(false); trigger.current?.focus(); }} onCleanupError={reportCleanup} onCleanupRecovered={() => { if (mounted.current) setCleanupError(""); }} />
  </div>;
}

function ReferenceDialog({ api, open, onActivate, disabled, stopSignal, onPreviewPlay, onClose, onCleanupError, onCleanupRecovered }: ReferencePickerProps & { open: boolean; onClose: () => void; onCleanupError: (reason: unknown) => void; onCleanupRecovered: () => void }) {
  const [request] = useState(() => api.request!.bind(api));
  const [chooseNative] = useState(() => api.chooseReference?.bind(api));
  const [file, setFile] = useState<File | null>(null);
  const [nativePath, setNativePath] = useState<string | null>(null);
  const [choosing, setChoosing] = useState(false);
  const [job, setJob] = useState<ReferenceJob | null>(null);
  const [uploading, setUploading] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [retiring, setRetiring] = useState(false);
  const [cleanupFailed, setCleanupFailed] = useState(false);
  const [progress, setProgress] = useState({ uploaded: 0, total: 1 });
  const [error, setError] = useState("");
  const [drag, setDrag] = useState("none");
  const picker = useRef<HTMLInputElement>(null);
  const chooseButton = useRef<HTMLButtonElement>(null);
  const mounted = useRef(false);
  const sequence = useRef(0);
  const controller = useRef<AbortController | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const token = useRef<string | null>(null);
  const nativeJob = useRef<ReferenceJob | null>(null);
  const pendingStart = useRef<Promise<unknown> | null>(null);
  const pickerSequence = useRef(0);
  const retirementQueue = useRef<Array<() => Promise<void>>>([]);
  const activeRetirement = useRef<Promise<boolean> | null>(null);
  const retirementFailed = useRef(false);
  const pendingKind = useRef<"file" | "native">("file");
  const owns = (epoch: number) => mounted.current && sequence.current === epoch;
  const drain = (): Promise<boolean> => {
    if (activeRetirement.current) return activeRetirement.current;
    if (retirementFailed.current) return Promise.resolve(false);
    if (!retirementQueue.current.length) return Promise.resolve(true);
    if (mounted.current) setRetiring(true);
    activeRetirement.current = (async () => {
      try {
        while (retirementQueue.current.length) { await retirementQueue.current[0](); retirementQueue.current.shift(); }
        return true;
      } catch (reason) {
        retirementFailed.current = true;
        if (mounted.current) setCleanupFailed(true);
        onCleanupError(reason); return false;
      } finally { activeRetirement.current = null; if (mounted.current) setRetiring(false); }
    })();
    return activeRetirement.current;
  };
  const retire = (resource: { token?: string; job?: ReferenceJob }) => { retirementQueue.current.push(referenceRetirement(request, resource)); return drain(); };
  const invalidate = () => {
    sequence.current++;
    pickerSequence.current++;
    controller.current?.abort(); controller.current = null;
    clearTimeout(timer.current);
    const retained = token.current; token.current = null;
    const currentNative = nativeJob.current; nativeJob.current = null;
    if (retained || currentNative) retirementQueue.current.push(referenceRetirement(request, { ...(retained ? { token: retained } : {}), ...(currentNative ? { job: currentNative } : {}) }));
    const pending = pendingStart.current; pendingStart.current = null;
    const kind = pendingKind.current;
    if (pending) {
      let retry: (() => Promise<void>) | undefined;
      retirementQueue.current.push(async () => {
        if (retry) { await retry(); return; }
        try { await pending; } catch (reason) {
          if (reason instanceof AggregateError) { retry = cleanupRetry(reason); throw reason; }
          if (kind === "native") throw reason;
        }
      });
    }
    return drain();
  };
  useLayoutEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; invalidate(); };
  }, []);
  useLayoutEffect(() => { if (open) chooseButton.current?.focus(); else setDrag("none"); }, [open]);
  const observe = (current: ReferenceJob, epoch: number) => {
    if (!owns(epoch)) return;
    setJob(current);
    if (nativeJob.current?.id === current.id) nativeJob.current = current;
    if (terminalReference(current)) return;
    timer.current = setTimeout(() => {
      if (!owns(epoch)) return;
      void referenceDeadline(request<ReferenceJob>("external_reference_status", { job_id: current.id }), controller.current?.signal)
        .then((updated) => {
          if (!updated || updated.id !== current.id) throw new Error("参考状态返回了不同的任务");
          observe(updated, epoch);
        }).catch((reason) => { if (owns(epoch)) setError(`读取准备状态失败：${String(reason)}`); });
    }, 300);
  };
  const select = (files: ArrayLike<File> | null) => {
    try {
      const selected = selectReferenceFile(files);
      void invalidate(); setFile(selected); setNativePath(null); setChoosing(false); setJob(null); setUploading(false); setCancelling(false); setError("");
    } catch (reason) { setError(String(reason)); }
  };
  const choose = async () => {
    if (!chooseNative) { picker.current?.click(); return; }
    const epoch = sequence.current;
    const selection = ++pickerSequence.current;
    setChoosing(true); setError("");
    try {
      const path = await referenceDeadline(chooseNative());
      if (!owns(epoch) || !path) return;
      if (typeof path !== "string") throw new Error("Native reference picker returned no path");
      setChoosing(false); void invalidate(); setNativePath(path); setFile(null); setJob(null); setUploading(false); setCancelling(false);
    } catch (reason) { if (owns(epoch)) setError(String(reason)); }
    finally { if (mounted.current && pickerSequence.current === selection) setChoosing(false); }
  };
  const start = async () => {
    if ((!file && !nativePath) || choosing || uploading || cancelling || retiring || retirementFailed.current || job && !terminalReference(job)) return;
    const cleanup = invalidate();
    const epoch = sequence.current;
    const cancellation = new AbortController(); controller.current = cancellation;
    setUploading(true); setError(""); setJob(null); setProgress({ uploaded: 0, total: file?.size ?? 1 });
    try {
      if (!await cleanup || !owns(epoch)) return;
      if (file) {
        const pending = uploadReferenceFile(api, file, { signal: cancellation.signal, onProgress: (uploaded, total) => { if (owns(epoch)) setProgress({ uploaded, total }); } });
        pendingKind.current = "file";
        pendingStart.current = pending;
        const result = await pending;
        if (!owns(epoch)) { await retire({ token: result.uploadToken, job: result.job }); return; }
        token.current = result.uploadToken;
        observe(result.job, epoch);
      } else {
        const pending = referenceDeadline(request<ReferenceJob>("start_external_reference", { path: nativePath }));
        pendingKind.current = "native";
        pendingStart.current = pending;
        const current = await pending;
        if (!current || typeof current.id !== "string" || !current.id || typeof current.state !== "string") throw new Error("Native reference start returned an invalid job");
        if (!owns(epoch)) { await retire({ job: current }); return; }
        nativeJob.current = current;
        observe(current, epoch);
      }
    } catch (reason) {
      if (reason instanceof AggregateError) {
        if (owns(epoch)) { retirementQueue.current.push(cleanupRetry(reason)); retirementFailed.current = true; setCleanupFailed(true); }
        onCleanupError(reason);
      }
      else if (owns(epoch) && !(reason instanceof DOMException && reason.name === "AbortError")) setError(String(reason));
    } finally { if (owns(epoch)) { pendingStart.current = null; setUploading(false); } }
  };
  const cancel = async () => {
    const cleanup = invalidate(); const epoch = sequence.current;
    setCancelling(true); setJob((current) => current ? { ...current, state: "cancelling" } : null); setError("");
    const released = await cleanup;
    if (!owns(epoch)) return;
    setCancelling(false); setUploading(false);
    if (released) setJob(null);
  };
  const dragOver = (event: DragEvent) => {
    if (!externalFiles(event.dataTransfer)) return;
    event.preventDefault();
    let valid = true;
    if (event.dataTransfer.files.length) { try { selectReferenceFile(event.dataTransfer.files); } catch { valid = false; } }
    else valid = Array.from(event.dataTransfer.items ?? []).filter((item) => item.kind === "file").length === 1;
    event.dataTransfer.dropEffect = valid ? "copy" : "none"; setDrag(valid ? "valid" : "invalid");
  };
  const keyboard = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); onClose(); }
    if (event.key !== "Tab") return;
    const controls = Array.from(event.currentTarget.querySelectorAll<HTMLElement>('button:not(:disabled), input:not([type="file"]):not(:disabled), audio[controls], [tabindex="0"]'));
    const first = controls[0]; const last = controls.at(-1);
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
  };
  return <div className="reference-overlay" hidden={!open}>
    <div className="reference-dialog" role="dialog" aria-modal="true" aria-label="外部音频参考" onKeyDown={keyboard}>
      <header><div><span className="eyebrow">REFERENCE AUDIO</span><h2>外部音频参考</h2></div><button type="button" className="quiet-button" aria-label="关闭参考窗口" onClick={onClose}>×</button></header>
      <p>仅用于本地参考分析，不导入素材库，也不会替换当前搜索结果。</p>
      <div className="reference-drop" role="group" aria-label="参考音频投放区" data-drag={drag} tabIndex={0} onDragOver={dragOver} onDragLeave={() => setDrag("none")} onDrop={(event) => { event.preventDefault(); event.stopPropagation(); setDrag("none"); select(externalFiles(event.dataTransfer) ? event.dataTransfer.files : null); }} onKeyDown={(event) => { if (event.target === event.currentTarget && ["Enter", " "].includes(event.key)) { event.preventDefault(); picker.current?.click(); } }}>
        <strong>将一份音频拖到这里</strong><span>WAV / MP3 / FLAC / AIF / AIFF / OGG · 1字节–30MiB</span>
        <input ref={picker} type="file" aria-label="参考音频文件" accept=".wav,.mp3,.flac,.aif,.aiff,.ogg" hidden onChange={(event) => { if (event.currentTarget.files?.length) select(event.currentTarget.files); event.currentTarget.value = ""; }} />
        <button ref={chooseButton} type="button" className="quiet-button" disabled={choosing} onClick={() => { void choose(); }}>选择参考音频</button>
        {chooseNative ? <button type="button" className="quiet-button" onClick={() => picker.current?.click()}>选择文件上传</button> : null}
      </div>
      {file ? <p className="reference-file"><strong>{file.name}</strong><span>{(file.size / 1024 / 1024).toFixed(2)} MiB</span></p> : null}
      {nativePath ? <p className="reference-file"><strong>{nativePath.split(/[\\/]/).at(-1)}</strong><span>本机路径 · 开始时校验</span></p> : null}
      <div className="reference-actions"><button type="button" className="primary-button" disabled={(!file && !nativePath) || choosing || uploading || cancelling || retiring || cleanupFailed || Boolean(job && !terminalReference(job))} onClick={() => { void start(); }}>开始准备参考</button>{uploading || job && !terminalReference(job) ? <button type="button" className="quiet-button" disabled={cancelling || retiring} onClick={() => { void cancel(); }}>取消参考准备</button> : null}</div>
      {(cancelling || retiring) && !job ? <p role="status">正在取消上一参考并等待清理…</p> : null}
      {cleanupFailed ? <button type="button" className="quiet-button" onClick={() => { retirementFailed.current = false; setCleanupFailed(false); void drain().then((success) => { if (mounted.current && success) { onCleanupRecovered(); if (job?.state === "cancelling") setJob(null); } }); }}>重试参考清理</button> : null}
      {uploading && file ? <div><progress aria-label="参考上传进度" value={progress.uploaded} max={progress.total} /><span>上传 {Math.round(progress.uploaded / progress.total * 100)}% · 上传完成后校验并准备</span></div> : null}
      {job ? <p role="status">{{ queued: "排队", running: "准备中", cancelling: "正在取消", completed: "参考准备完成", failed: "准备失败", cancelled: "已取消准备" }[job.state] ?? job.state}{job.phase ? ` · ${job.phase}` : ""}{job.totalWindows ? ` · ${job.completedWindows ?? 0}/${job.totalWindows} 窗口` : ""}{job.error ? `：${job.error}` : ""}</p> : null}
      {job?.state === "completed" && job.reference ? <div className="reference-ready"><span>{job.reference.durationSeconds.toFixed(2)} 秒 · 参考就绪</span><button type="button" className="primary-button" disabled={disabled} onClick={() => { if (mounted.current && !disabled) onActivate(job.reference!); }}>搜索此参考的相似音效</button></div> : null}
      {open && job?.state === "completed" && job.reference ? <ReferenceAudition key={job.id} api={api} job={job} stopSignal={stopSignal} onPreviewPlay={onPreviewPlay} onCleanupError={onCleanupError} /> : null}
      {error ? <div role="alert">{error}{job && !terminalReference(job) ? <button type="button" className="quiet-button" onClick={() => { clearTimeout(timer.current); setError(""); observe(job, sequence.current); }}>重试读取准备状态</button> : null}</div> : null}
      <p className="reference-note">最多1小时，超限拒绝、不截断。点击搜索才应用届时的筛选、检索策略与完整父结果范围。备份只保存参考向量，不包含源音频。</p>
    </div>
  </div>;
}

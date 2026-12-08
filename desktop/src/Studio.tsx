import { type RefObject, useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { AudioFileRecord } from "./contracts";
import type { DesktopApi } from "./lib/backend";
import { installStudioCloseGuard } from "./studio-close-guard";
import { createEffect, createLayer, createProject, effectDefinitions, type Effect, type Layer, type LayerProject, type ProjectSummary, type RenderJob, type SavedProject } from "./studio-model";
import "./styles/studio.css";

interface StudioProps { api: DesktopApi; visible: boolean; addition: { sequence: number; files: AudioFileRecord[] }; stopSignal?: number; onPreviewPlay?: () => void; beforeRestartRef?: RefObject<(() => Promise<void>) | null> }

function Numeric({ label, value, onChange, min, max, step = .1 }: { label: string; value: number; onChange(value: number): void; min: number; max: number; step?: number }) {
  return <label className="studio-field"><span>{label}</span><input type="number" aria-label={label} value={value} min={min} max={max} step={step} onChange={(event) => { const next = Number(event.target.value); if (Number.isFinite(next)) onChange(next); }} /></label>;
}

export default function Studio({ api, visible, addition, stopSignal = 0, onPreviewPlay, beforeRestartRef }: StudioProps) {
  const [project, setProject] = useState<LayerProject>(createProject);
  const [selectedId, setSelectedId] = useState("");
  const [loaded, setLoaded] = useState(false);
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [closeReady, setCloseReady] = useState(false);
  const [closing, setClosing] = useState(false);
  const [closeError, setCloseError] = useState("");
  const [deletion, setDeletion] = useState<{ kind: "project" | "preset"; name: string; id: string; revision: number | string } | null>(null);
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [status, setStatus] = useState("正在恢复项目…");
  const [error, setError] = useState("");
  const [switching, setSwitching] = useState(false);
  const [format, setFormat] = useState("wav");
  const [stems, setStems] = useState(false);
  const [destination, setDestination] = useState("");
  const [effectType, setEffectType] = useState("lowpass");
  const [presets, setPresets] = useState<{ name: string; effects: Effect[]; revision: string | number }[]>([]);
  const [presetName, setPresetName] = useState("");
  const [jobs, setJobs] = useState<RenderJob[]>([]);
  const [activeJob, setActiveJob] = useState("");
  const [rendering, setRendering] = useState(false);
  const saved = useRef<{ id: string | null; revision: number }>({ id: null, revision: 0 });
  const signature = useRef(JSON.stringify(project));
  const current = useRef(project);
  const pending = useRef<Promise<unknown>>(Promise.resolve());
  const transition = useRef<Promise<unknown>>(Promise.resolve());
  const closeGuard = useRef<ReturnType<typeof installStudioCloseGuard> | null>(null);
  const closingNow = useRef(false);
  const pendingPreset = useRef<{ name: string; effects: Effect[] } | null>(null);
  const flush = useRef<() => Promise<unknown>>(async () => {});
  const added = useRef(0);
  const undo = useRef<LayerProject[]>([]);
  const redo = useRef<LayerProject[]>([]);
  const previewAudio = useRef<HTMLAudioElement>(null);
  const request = api.request!;

  const edit = useCallback((next: LayerProject) => {
    if (closingNow.current) return;
    undo.current = [...undo.current.slice(-49), current.current];
    redo.current = [];
    current.current = next;
    setProject(next);
    setStatus("有修改，等待自动保存…");
  }, []);

  const save = useCallback(() => {
    const snapshot = current.current;
    const operation = pending.current.catch(() => undefined).then(async () => {
      const text = JSON.stringify(snapshot);
      if (signature.current === text && saved.current.id) return saved.current;
      setStatus("正在保存…");
      const result = await request<SavedProject>("save_project", { project: snapshot, project_id: saved.current.id, expected_revision: saved.current.revision });
      saved.current = { id: result.id, revision: result.revision };
      signature.current = text;
      setStatus(current.current === snapshot ? `已自动保存 · 版本 ${result.revision}` : "新修改等待保存…");
      setProjects(await request<ProjectSummary[]>("list_projects"));
      return saved.current;
    });
    pending.current = operation;
    return operation;
  }, [request]);

  const persistPreset = async () => {
    const snapshot = pendingPreset.current;
    if (!snapshot) return;
    setPresets(await request<typeof presets>("effect_presets", snapshot));
    if (pendingPreset.current === snapshot) pendingPreset.current = null;
  };

  flush.current = async () => {
    await transition.current.catch(() => undefined);
    await persistPreset();
    await pending.current.catch(() => undefined);
    if (loaded && signature.current !== JSON.stringify(current.current)) await save();
  };
  useEffect(() => {
    if (!beforeRestartRef) return;
    beforeRestartRef.current = async () => {
      if (rendering || closing || switching) throw new Error("先等分层工作台的任务完成再重启");
      await flush.current();
    };
    return () => { beforeRestartRef.current = null; };
  }, [beforeRestartRef, rendering, closing, switching]);
  useEffect(() => {
    const guard = installStudioCloseGuard({ save: () => flush.current(), onBusy: (busy) => { closingNow.current = busy; setClosing(busy); }, onError: setCloseError, onReady: () => { setCloseReady(true); setCloseError(""); } });
    closeGuard.current = guard;
    return () => { guard.dispose(); closeGuard.current = null; };
  }, []);

  useEffect(() => {
    let active = true;
    const restore = async () => {
      setError("");
      const list = await request<ProjectSummary[]>("list_projects");
      const latest = list.length ? await request<SavedProject>("load_project", { project_id: list[0].id }) : null;
      const restoredPresets = await request<typeof presets>("effect_presets");
      if (!active) return;
      setProjects(list);
      if (latest) {
        saved.current = { id: latest.id, revision: latest.revision };
        current.current = latest.project;
        signature.current = JSON.stringify(latest.project);
        setProject(latest.project);
        setSelectedId(latest.project.layers[0]?.id || "");
      }
      setStatus(latest ? "已恢复上次项目" : "从搜索结果加入素材开始");
      setLoaded(true);
      setPresets(restoredPresets);
    };
    void restore().catch((reason) => { if (active) setError(String(reason)); });
    return () => { active = false; };
  }, [request, loadAttempt]);

  useEffect(() => {
    if (!loaded || !closeReady || closing || switching || deletion || addition.sequence <= added.current) return;
    const incoming = addition.files.map(createLayer);
    if (current.current.layers.length + incoming.length > 64) { setError("每个项目最多 64 层，请减少本次选择"); added.current = addition.sequence; return; }
    added.current = addition.sequence;
    edit({ ...current.current, layers: [...current.current.layers, ...incoming] });
    if (incoming[0]) setSelectedId(incoming[0].id);
  }, [addition, loaded, closeReady, closing, switching, deletion, edit]);

  useEffect(() => {
    if (!loaded || !closeReady || switching || closing || deletion || signature.current === JSON.stringify(project)) return;
    const timer = setTimeout(() => { if (!closingNow.current) void save().catch((reason) => { setError(String(reason)); setStatus("保存失败，修改仍保留在当前窗口"); }); }, 750);
    return () => clearTimeout(timer);
  }, [project, loaded, closeReady, switching, closing, deletion, save]);

  useEffect(() => {
    if (!visible) previewAudio.current?.pause();
  }, [visible]);
  useEffect(() => { previewAudio.current?.pause(); }, [stopSignal]);

  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const latest = await request<RenderJob[]>("render_history");
        if (!active) return;
        setJobs(latest);
        const running = latest.find((job) => ["running", "cancelling"].includes(job.state));
        setRendering(Boolean(running));
        if (running?.project_id === saved.current.id) setActiveJob(running.id);
      } catch (reason) { if (active) setError(String(reason)); }
      finally { if (active) timer = setTimeout(poll, 1000); }
    };
    void poll();
    return () => { active = false; clearTimeout(timer); };
  }, [request]);

  const changeProject = async (id: string) => {
    if (closingNow.current) return;
    setSwitching(true);
    setError("");
    try {
      await flush.current();
      const next = id ? await request<SavedProject>("load_project", { project_id: id }) : null;
      const value = next?.project || createProject();
      saved.current = { id: next?.id || null, revision: next?.revision || 0 };
      signature.current = JSON.stringify(value);
      current.current = value;
      undo.current = []; redo.current = [];
      setProject(value);
      setSelectedId(value.layers[0]?.id || "");
      setStatus(next ? "已载入项目" : "新项目");
      setActiveJob("");
    } catch (reason) { setError(String(reason)); }
    finally { setSwitching(false); }
  };

  const confirmDeletion = async () => {
    if (!deletion || closingNow.current) return;
    setSwitching(true);
    setError("");
    try {
      await pending.current;
      if (deletion.kind === "project") {
        await request("delete_project", { project_id: deletion.id, expected_revision: deletion.revision });
        const value = createProject();
        saved.current = { id: null, revision: 0 };
        signature.current = JSON.stringify(value);
        current.current = value;
        undo.current = []; redo.current = [];
        previewAudio.current?.pause();
        setProject(value); setSelectedId(""); setActiveJob("");
        setProjects((items) => items.filter((item) => item.id !== deletion.id));
        setStatus("项目定义已删除，音频文件保留");
      } else {
        setPresets(await request<typeof presets>("delete_effect_preset", { name: deletion.name, expected_revision: deletion.revision }));
      }
      setDeletion(null);
    } catch (reason) { setError(String(reason)); }
    finally { setSwitching(false); }
  };

  const render = async () => {
    if (closingNow.current) return;
    setRendering(true); setError("");
    try {
      const revision = await save();
      const result = await request<{ jobId: string }>("render_project", { project_id: revision.id, expected_revision: revision.revision, format, stems, destination: destination || null });
      setActiveJob(result.jobId);
      setJobs(await request<RenderJob[]>("render_history"));
    } catch (reason) { setError(String(reason)); setRendering(false); }
  };

  const layer = project.layers.find((item) => item.id === selectedId);
  const updateLayer = (change: Partial<Layer>) => { if (layer) edit({ ...project, layers: project.layers.map((item) => item.id === layer.id ? { ...item, ...change } : item) }); };
  const changeEffect = (index: number, effect: Effect) => { if (layer) updateLayer({ effects: layer.effects.map((item, position) => position === index ? effect : item) }); };
  const moveEffect = (index: number, direction: number) => { if (layer) { const effects = [...layer.effects]; [effects[index], effects[index + direction]] = [effects[index + direction], effects[index]]; updateLayer({ effects }); } };
  const projectJobs = jobs.filter((job) => job.project_id === saved.current.id);
  const recent = projectJobs.find((job) => job.id === activeJob) || projectJobs.find((job) => job.state === "completed");
  const blocked = !loaded || !closeReady || switching || closing || Boolean(deletion);
  const extent = Math.max(1, ...project.layers.map((item) => item.offset + ((item.trimEnd ?? item.trimStart + 1) - item.trimStart) * item.loops / item.speed));
  const changeHistory = (backward: boolean) => {
    if (closingNow.current) return;
    const source = backward ? undo : redo;
    const target = backward ? redo : undo;
    const next = source.current.pop();
    if (!next) return;
    target.current.push(current.current);
    current.current = next;
    setProject(next);
    setStatus("修改等待自动保存…");
  };

  return <section className="studio-workspace" data-close-guard={closeReady ? "ready" : "pending"} style={{ display: visible ? undefined : "none" }} aria-label="效果与分层">
    <header className="studio-heading"><div><p className="eyebrow">NON-DESTRUCTIVE LAYER STUDIO</p><h1>分层工作区</h1><small role="status">{status}</small></div>
      <div className="studio-actions"><select aria-label="载入分层项目" value={saved.current.id || ""} disabled={blocked} onChange={(event) => { transition.current = changeProject(event.target.value); }}><option value="">选择项目</option>{projects.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select>
        <button className="quiet-button" disabled={blocked} onClick={() => { transition.current = changeProject(""); }}>新建项目</button>
        <button className="quiet-button" disabled={blocked || !saved.current.id || projectJobs.some((job) => ["running", "cancelling"].includes(job.state))} onClick={() => setDeletion({ kind: "project", name: project.name, id: saved.current.id!, revision: saved.current.revision })}>删除项目</button>
        <button className="quiet-button" disabled={blocked || !undo.current.length} onClick={() => changeHistory(true)}>撤销</button><button className="quiet-button" disabled={blocked || !redo.current.length} onClick={() => changeHistory(false)}>重做</button>
      </div>
    </header>
    {error ? <p role="alert" className="error-banner">{error}</p> : null}
    {!loaded && error ? <button onClick={() => setLoadAttempt((attempt) => attempt + 1)}>重试载入</button> : null}
    {closeError || closing ? createPortal(<div role={closing ? "status" : "alert"} className={`studio-close-notice${closing ? " studio-close-notice--closing" : ""}`}>{closing ? "正在保存并关闭…" : closeError}{!closing ? <button onClick={() => { void closeGuard.current?.retry(); }}>{closeReady ? "重试保存并关闭" : "重试关闭保护"}</button> : null}</div>, document.body) : null}
    {deletion ? <div role="alertdialog" aria-modal="true" aria-label="删除定义确认"><p>确认删除{deletion.kind === "project" ? "项目" : "预设"}“{deletion.name}”？仅删除定义，不会删除源音频或已导出音频。{deletion.kind === "project" ? "当前项目未保存的修改也将丢弃。" : "已应用到项目的效果链不变。"}</p><button disabled={switching || closing} onClick={() => setDeletion(null)}>取消删除</button><button disabled={switching || closing} onClick={() => { transition.current = confirmDeletion(); }}>确认删除定义</button></div> : null}
    <fieldset disabled={blocked} className="studio-body">
      <section className="studio-arrangement">
        <label className="studio-field"><span>项目名称 / 输出文件名</span><input aria-label="项目名称" value={project.name} maxLength={120} onChange={(event) => edit({ ...project, name: event.target.value })} /></label>
        <div className="studio-section-title"><h2>素材层 · {project.layers.length}</h2><button className="quiet-button" disabled={!project.layers.length} onClick={() => edit({ ...project, layers: project.layers.map((item) => ({ ...item, offset: 0 })) })}>全部对齐起点</button></div>
        <div className="studio-timeline-ruler"><span>0 s</span><span>{(extent / 2).toFixed(2)} s</span><span>{extent.toFixed(2)} s</span></div>
        {!project.layers.length ? <p className="studio-empty">回到搜索，选择素材后点击“加入分层”。原始音频始终只读。</p> : null}
        {project.layers.map((item, index) => <div key={item.id} className={`studio-track ${item.id === selectedId ? "studio-track--active" : ""}`}>
          <button className="studio-track-title" onClick={() => setSelectedId(item.id)}><span>{String(index + 1).padStart(2, "0")}</span><strong>{item.name}</strong><small>{item.mute ? "静音" : item.solo ? "独奏" : `${item.gainDb} dB`}</small></button>
          <button className="studio-timeline" aria-label={`编辑层 ${item.name}`} onClick={() => setSelectedId(item.id)}><span style={{ left: `${item.offset / extent * 100}%`, width: `${Math.max(.5, (((item.trimEnd ?? item.trimStart + 1) - item.trimStart) * item.loops / item.speed) / extent * 100)}%` }}>{item.offset.toFixed(2)} s</span></button>
        </div>)}
        <details className="studio-render-settings" open><summary>渲染设置</summary><div className="studio-field-grid">
          <Numeric label="总增益 (dB)" value={project.masterGainDb} min={-60} max={12} step={.5} onChange={(value) => edit({ ...project, masterGainDb: value })} />
          <Numeric label="尾音 (秒)" value={project.tail} min={0} max={30} onChange={(value) => edit({ ...project, tail: value })} />
          <Numeric label="随机种子" value={project.seed} min={0} max={2147483647} step={1} onChange={(value) => edit({ ...project, seed: value })} />
          <label className="studio-field"><span>采样率</span><select aria-label="渲染采样率" value={project.sampleRate} onChange={(event) => edit({ ...project, sampleRate: Number(event.target.value) })}>{[22050, 44100, 48000, 88200, 96000, 192000].map((rate) => <option key={rate} value={rate}>{rate} Hz</option>)}</select></label>
          <label className="studio-field"><span>位深</span><select aria-label="渲染位深" value={project.bitDepth} onChange={(event) => edit({ ...project, bitDepth: Number(event.target.value) })}>{[16, 24, 32].map((depth) => <option key={depth} value={depth}>{depth}{depth === 32 ? " 浮点 WAV" : " bit"}</option>)}</select></label>
          <label className="studio-field"><span>声道</span><select aria-label="渲染声道" value={project.channels} onChange={(event) => edit({ ...project, channels: Number(event.target.value) })}><option value={1}>单声道</option><option value={2}>立体声</option></select></label>
          <label className="studio-field"><span>格式</span><select aria-label="渲染格式" value={format} onChange={(event) => setFormat(event.target.value)}>{["wav", "flac", "mp3", "aac"].map((value) => <option key={value}>{value}</option>)}</select></label>
        </div><div className="studio-actions"><label><input type="checkbox" checked={project.limiter} onChange={(event) => edit({ ...project, limiter: event.target.checked })} /> 安全限幅</label><label><input type="checkbox" checked={stems} onChange={(event) => setStems(event.target.checked)} /> 同时导出单层（含总增益）</label></div>
        <button className="quiet-button" onClick={() => { void api.chooseExport?.().then((path) => { if (path) setDestination(path); }).catch((reason) => setError(String(reason))); }}>选择输出目录</button><small className="studio-path">{destination || "个人数据目录 / exports"}</small>
        <p className="studio-hint">离线处理后试听，与导出共用处理链；不会覆盖同名文件。FLAC 使用 16/24 bit，MP3/AAC 为有损编码。</p></details>
      </section>
      <aside className="studio-inspector" aria-label="分层参数">
        {layer ? <>
          <div className="studio-section-title"><h2>当前层</h2><button className="quiet-button" onClick={() => { edit({ ...project, layers: project.layers.filter((item) => item.id !== layer.id) }); setSelectedId(project.layers.find((item) => item.id !== layer.id)?.id || ""); }}>移除层</button></div>
          <label className="studio-field"><span>层名称</span><input aria-label="层名称" value={layer.name} onChange={(event) => updateLayer({ name: event.target.value })} /></label>
          <div className="studio-actions">{([["mute", "静音"], ["solo", "独奏"], ["reverse", "倒放"]] as const).map(([key, label]) => <label key={key}><input type="checkbox" checked={layer[key]} onChange={(event) => updateLayer({ [key]: event.target.checked })} /> {label}</label>)}</div>
          <div className="studio-field-grid">
            {([["offset", "偏移 (秒)", 0, 3600, .01], ["trimStart", "裁切起点 (秒)", 0, 3600, .01], ["gainDb", "层增益 (dB)", -60, 24, .5], ["pan", "声像 (-1 左 / 1 右)", -1, 1, .05], ["speed", "速度倍率", .25, 4, .05], ["pitch", "音高 (半音)", -24, 24, 1], ["fadeIn", "淡入 (秒)", 0, 60, .01], ["fadeOut", "淡出 (秒)", 0, 60, .01], ["loops", "循环次数", 1, 32, 1]] as const).map(([key, label, min, max, step]) => <Numeric key={key} label={label} value={layer[key]} min={min} max={max} step={step} onChange={(value) => updateLayer({ [key]: value })} />)}
            <label className="studio-field"><span>裁切终点 (留空至结尾)</span><input aria-label="裁切终点" type="number" min={0} max={3600} step={.01} value={layer.trimEnd ?? ""} onChange={(event) => updateLayer({ trimEnd: event.target.value === "" ? null : Number(event.target.value) })} /></label>
          </div>
          <div className="studio-section-title"><h2>效果链</h2><span>{layer.effects.length} / 16</span></div>
          <div className="studio-actions"><select aria-label="添加效果" value={effectType} onChange={(event) => setEffectType(event.target.value)}>{Object.entries(effectDefinitions).map(([key, definition]) => <option key={key} value={key}>{definition.name}</option>)}</select><button className="quiet-button" disabled={layer.effects.length >= 16} onClick={() => updateLayer({ effects: [...layer.effects, createEffect(effectType)] })}>添加效果</button></div>
          {layer.effects.map((effect, index) => <section className="studio-effect" key={`${layer.id}-${index}-${effect.type}`}><div className="studio-section-title"><strong>{index + 1}. {effectDefinitions[effect.type].name}</strong><label><input type="checkbox" checked={effect.bypass} onChange={(event) => changeEffect(index, { ...effect, bypass: event.target.checked })} /> 旁通</label></div>
            <div className="studio-field-grid">{Object.entries(effectDefinitions[effect.type].parameters).map(([key, [label, min, max, , step]]) => <Numeric key={key} label={label} value={Number(effect[key])} min={min} max={max} step={step} onChange={(value) => changeEffect(index, { ...effect, [key]: value })} />)}</div>
            <div className="studio-actions"><button className="quiet-button" disabled={index === 0} onClick={() => moveEffect(index, -1)}>上移</button><button className="quiet-button" disabled={index === layer.effects.length - 1} onClick={() => moveEffect(index, 1)}>下移</button><button className="quiet-button" onClick={() => changeEffect(index, createEffect(effect.type))}>重置</button><button className="quiet-button" onClick={() => updateLayer({ effects: layer.effects.filter((_, position) => position !== index) })}>移除效果</button></div>
          </section>)}
          <details className="studio-presets"><summary>本地效果链预设</summary><div className="studio-actions"><input aria-label="预设名称" placeholder="预设名称" maxLength={100} value={presetName} onChange={(event) => setPresetName(event.target.value)} /><button className="quiet-button" disabled={!presetName.trim()} onClick={() => {
            if (closingNow.current) return;
            pendingPreset.current = { name: presetName, effects: structuredClone(layer.effects) };
            setSwitching(true);
            transition.current = persistPreset();
            void transition.current.catch((reason) => setError(String(reason))).finally(() => setSwitching(false));
          }}>保存预设</button></div><select aria-label="应用效果链预设" value="" onChange={(event) => { const preset = presets.find((item) => item.name === event.target.value); if (preset) updateLayer({ effects: structuredClone(preset.effects) }); }}><option value="">选择预设替换效果链</option>{presets.map((preset) => <option key={preset.name}>{preset.name}</option>)}</select>{presets.map((preset) => <button key={preset.name} className="quiet-button" aria-label={`删除预设 ${preset.name}`} onClick={() => setDeletion({ kind: "preset", name: preset.name, id: preset.name, revision: preset.revision })}>删除预设 {preset.name}</button>)}</details>
          <details className="studio-automation"><summary>增益 / 声像自动化</summary><p className="studio-hint">时间以该层裁切、速度处理后的起点计算；有点时替代静态参数，点间线性变化。</p>{(["gainDb", "pan"] as const).map((parameter) => <section key={parameter}><div className="studio-section-title"><strong>{parameter === "gainDb" ? "增益 (dB)" : "声像"}</strong><button className="quiet-button" disabled={layer.automation[parameter].length >= 100} onClick={() => { const points = layer.automation[parameter]; updateLayer({ automation: { ...layer.automation, [parameter]: [...points, [points.length ? Math.max(...points.map((point) => point[0])) + 1 : 0, layer[parameter]]] } }); }}>添加{parameter === "gainDb" ? "增益" : "声像"}点</button></div>{layer.automation[parameter].map((point, index) => <div className="studio-actions" key={index}>{[0, 1].map((axis) => <Numeric key={axis} label={`${parameter === "gainDb" ? "增益" : "声像"}点 ${index + 1} ${axis === 0 ? "时间 (秒)" : "值"}`} value={point[axis]} min={axis === 0 ? 0 : parameter === "gainDb" ? -60 : -1} max={axis === 0 ? 3600 : parameter === "gainDb" ? 24 : 1} onChange={(value) => updateLayer({ automation: { ...layer.automation, [parameter]: layer.automation[parameter].map((item, position) => position === index ? item.map((entry, coordinate) => coordinate === axis ? value : entry) : item) } })} />)}<button className="quiet-button" onClick={() => updateLayer({ automation: { ...layer.automation, [parameter]: layer.automation[parameter].filter((_, position) => position !== index) } })}>删除点</button></div>)}</section>)}</details>
        </> : <p className="studio-empty">选择左侧素材层，编辑参数和效果。</p>}
      </aside>
    </fieldset>
    <footer className="studio-render-bar"><div className="studio-actions"><button className="library-button" disabled={blocked || rendering || !project.layers.length} onClick={() => { transition.current = render(); }}>{rendering ? "后台渲染中…" : "渲染并试听"}</button>{rendering && activeJob && projectJobs.some((job) => job.id === activeJob && ["running", "cancelling"].includes(job.state)) ? <button className="quiet-button" disabled={closing} onClick={() => { void request("cancel_render", { job_id: activeJob }).catch((reason) => setError(String(reason))); }}>取消渲染</button> : null}<span className="studio-hint">{project.layers.length} 层 · 预计 {(extent + project.tail).toFixed(2)} s</span></div>
      {recent ? <div className="studio-render-result"><span>{({ running: "后台处理中", cancelling: "正在取消", cancelled: "已取消", failed: "渲染失败", completed: "渲染完成", interrupted: "上次任务中断" } as Record<string, string>)[recent.state] || recent.state}{recent.result?.revision ? ` · 项目版本 ${recent.result.revision}` : ""}</span>{recent.error ? <small role="alert">{recent.error}</small> : null}{recent.state === "completed" && recent.result?.previewPath ? <audio ref={previewAudio} aria-label="分层渲染试听" controls src={api.toAssetUrl(recent.result.previewPath)} onPlay={onPreviewPlay} /> : null}<details><summary>输出文件与历史</summary>{jobs.map((job) => <div key={job.id}><small>{job.state} · {job.id.slice(0, 8)}</small>{job.result?.outputs.map((output) => <p key={output.path} className="studio-path">{output.path}</p>)}{job.error ? <p>{job.error}</p> : null}</div>)}</details></div> : null}
    </footer>
  </section>;
}

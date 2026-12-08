import { useEffect, useState } from "react";
import { useIndexActions } from "./index-actions";
import type { LibraryRecord } from "./contracts";
import type { IndexJob, StatusRefresh } from "./status-controller";
import "./styles/index-progress.css";

interface IndexProgressPanelProps {
  actions?: ReturnType<typeof useIndexActions>;
  presentation?: "summary" | "page";
  onOpen?: () => void;
  jobs: IndexJob[];
  libraries: LibraryRecord[];
  refresh?: StatusRefresh;
  statusError?: string | null;
  owner?: object;
  onControl: (jobId: string, action: "pause" | "resume" | "cancel") => Promise<void>;
  onRemove?: (library: LibraryRecord) => Promise<void>;
  onScan: (library: LibraryRecord) => Promise<void>;
  onRefresh: () => Promise<void>;
}

const stageLabels: Record<string, string> = {
  discover: "发现文件", metadata: "提取文件信息", models: "准备模型", vectors: "生成向量", ucs: "UCS 分类", saving: "保存索引",
  scanning: "扫描素材库", indexing: "建立索引", queued: "等待执行", pausing: "完成当前素材后暂停", cancelling: "正在取消",
  completed: "已完成", paused: "已暂停", cancelled: "已取消", failed: "失败",
};
const stoppedStates = new Set(["completed", "paused", "cancelled", "failed"]);
const transitionalStates = new Set(["pausing", "cancelling"]);
const stageOf = (job: IndexJob) => stoppedStates.has(job.state) || transitionalStates.has(job.state) ? job.state : job.progress?.version === 1 ? job.progress.stage : job.state;
const nameOf = (job: IndexJob) => job.library_name || job.library_root?.split(/[\\/]/).filter(Boolean).pop() || `任务 ${job.id}`;
const normalizedRoot = (root: string) => root.replace(/\\/g, "/").replace(/\/+$/, "").toLowerCase();
const hasFailures = (job: IndexJob) => job.failed > 0 || Boolean(job.error) || job.progress?.version === 1 && (job.progress.metadata.failed > 0 || job.progress.vectors.failed > 0 || job.progress.ucs.failed > 0 || job.progress.recentErrors.length > 0);
const labelOf = (job: IndexJob) => stageOf(job) === "completed" && hasFailures(job) ? "已完成（部分失败）" : stageLabels[stageOf(job)] || stageOf(job) || "进度未知";

export function hasIndexSummary({ jobs, refresh, statusError, actions }: Pick<IndexProgressPanelProps, "jobs" | "refresh" | "statusError" | "actions">) {
  if (statusError || refresh?.state === "failed" || refresh?.error || actions?.busyKeys.size) return true;
  const cancelled = new Set(jobs.filter((job) => job.state === "cancelled").map((job) => `job:${job.id}`));
  return Object.keys(actions?.actionErrors ?? {}).some((key) => !cancelled.has(key))
    || jobs.some((job) => job.state !== "cancelled" && (job.state !== "completed" || hasFailures(job) || refresh?.jobIds.includes(job.id)));
}

function refreshLabel(refresh: StatusRefresh | undefined, jobId?: string) {
  if (refresh?.state === "failed") return "刷新失败，已写入数据保留";
  if (refresh?.state === "refreshing") return "正在刷新素材库 / UCS 分类";
  if (refresh?.state === "waiting") return "等待刷新素材库 / UCS 分类";
  if (refresh?.state === "ready" && (!jobId || refresh.jobIds.includes(jobId))) return "UCS 分类已更新";
  return "等待刷新确认";
}

function StageCount({ label, name, processed, total, active }: { label: string; name: string; processed: number; total: number | null; active: boolean }) {
  return <>
    <span className="index-progress__count">{total === null ? `已处理 ${processed.toLocaleString()} · 总量待确认` : total === 0 ? "无需处理（0 个）" : `${processed.toLocaleString()} / ${total.toLocaleString()}`}</span>
    {total === 0 || total === null && !active ? null : <progress aria-label={`${label}进度 ${name}`} max={total ?? undefined} value={total === null ? undefined : processed} />}
  </>;
}

function JobStages({ job, refresh }: { job: IndexJob; refresh?: StatusRefresh }) {
  const progress = job.progress?.version === 1 ? job.progress : undefined;
  if (!progress) return <p className="index-progress__hint">旧任务未提供分阶段进度；提取、向量与 UCS 计数未知。</p>;
  const name = nameOf(job);
  const stage = stageOf(job);
  const planReady = progress.indexPlanReady ?? progress.discoveryComplete;
  return <ol className="index-progress__stages">
    <li aria-current={stage === "discover" ? "step" : undefined}><strong>发现文件</strong><span>{progress.discoveryComplete ? "发现完成" : stage === "discover" ? "正在发现" : "发现未完成"} · {progress.discovered.toLocaleString()} 个</span>{!progress.discoveryComplete && stage === "discover" ? <progress aria-label={`发现文件进度 ${name}`} /> : null}</li>
    <li aria-current={stage === "metadata" ? "step" : undefined}><strong>提取文件信息</strong><StageCount label="提取文件信息" name={name} processed={progress.metadata.processed} total={progress.metadata.total} active={stage === "metadata"} /><small>提取 {progress.metadata.extracted} · 无内嵌信息 {progress.metadata.empty} · 不支持提取 {progress.metadata.unsupported} · 失败 {progress.metadata.failed} · 复用 {progress.metadata.reused}</small><small title="源标签读取，不覆盖个人值">含描述 {progress.metadata.description} · 含关键词 {progress.metadata.keywords}</small></li>
    <li aria-current={stage === "models" ? "step" : undefined}><strong>准备模型</strong><span>{stage === "models" ? "正在准备模型" : "按需准备，状态以任务阶段为准"}</span>{stage === "models" ? <progress aria-label={`准备模型进度 ${name}`} /> : null}</li>
    {(["vectors", "ucs"] as const).map((key) => <li key={key} aria-current={stage === key ? "step" : undefined}><strong>{stageLabels[key]}</strong><StageCount label={stageLabels[key]} name={name} processed={progress[key].processed} total={planReady ? progress[key].total : null} active={stage === key} /><small>写入 {progress[key].written} · 复用 {progress[key].reused} · 失败 {progress[key].failed}</small></li>)}
    <li aria-current={stage === "saving" ? "step" : undefined}><strong>保存索引</strong><span>{stage === "saving" ? "正在保存，等待后端确认" : stage === "completed" ? "后端已完成" : "等待后端确认"}</span>{stage === "saving" ? <progress aria-label={`保存索引进度 ${name}`} /> : null}</li>
    <li><strong>界面刷新</strong><span>{refreshLabel(refresh, job.id)}</span></li>
  </ol>;
}

export default function IndexProgressPanel({ actions, presentation = "summary", compact = false, onOpen, jobs: allJobs, libraries, refresh, statusError, owner, onControl, onScan, onRemove, onRefresh }: IndexProgressPanelProps & { compact?: boolean }) {
  const [removingId, setRemovingId] = useState<string | null>(null);
  useEffect(() => { setRemovingId(null); }, [owner]);
  const localActions = useIndexActions(owner);
  const { busyKeys, actionErrors, run } = actions ?? localActions;
  const cancelledKeys = new Set(allJobs.filter((job) => stageOf(job) === "cancelled").map((job) => `job:${job.id}`));
  const jobs = allJobs.filter((job) => !cancelledKeys.has(`job:${job.id}`));
  const focusedJob = jobs.find((job) => !stoppedStates.has(stageOf(job))) ?? jobs[0];
  const isHistory = (job: IndexJob) => stageOf(job) === "completed" && job.id !== jobs[0]?.id && job.id !== focusedJob?.id;
  const visibleJobs = jobs.filter((job) => !isHistory(job));
  const historyJobs = jobs.filter(isHistory);
  const failure = [...new Set([statusError, refresh?.error].filter(Boolean))].join("；");
  const actionFailure = presentation === "summary" ? Object.entries(actionErrors).filter(([key]) => !cancelledKeys.has(key)).map(([, error]) => error).join("；") : "";
  const refreshFailed = Boolean(failure) || refresh?.state === "failed";
  const failedJobs = jobs.filter((job) => hasFailures(job) || stageOf(job) === "failed").length;
  const progress = focusedJob?.progress?.version === 1 ? focusedJob.progress : undefined;
  const planReady = progress && (progress.indexPlanReady ?? progress.discoveryComplete);
  const renderJob = (job: IndexJob) => {
    const name = nameOf(job);
    const jobStage = stageOf(job);
    const key = `job:${job.id}`;
    const currentPath = job.progress?.version === 1 ? job.progress.currentPath ?? job.current_path : job.current_path;
    const canResume = ["paused", "failed"].includes(jobStage);
    const canPause = !stoppedStates.has(jobStage) && !transitionalStates.has(jobStage);
    return <article key={job.id} className="index-progress__job" aria-label={`索引任务 ${name}`}>
      <header><strong title={job.library_root}>{name}</strong><span>{labelOf(job)}</span></header>
      <JobStages job={job} refresh={refresh} />
      {currentPath ? <p className="index-progress__path" title={currentPath}>{currentPath.split(/[\\/]/).pop()}</p> : null}
      {job.error ? <p className="index-progress__error">{job.error}</p> : null}
      {job.progress?.version === 1 && job.progress.recentErrors.length ? <ul className="index-progress__errors" aria-label={`最近错误 ${name}`}>{job.progress.recentErrors.map((error, index) => <li key={`${error.path}:${error.stage}:${index}`}><span title={error.path}>{error.path.split(/[\\/]/).pop()}</span><span>{stageLabels[error.stage] || error.stage}</span><span>{error.message}</span></li>)}</ul> : null}
      {canResume || canPause ? <button type="button" className="quiet-button" aria-label={`${canResume ? "继续 / 重试" : "暂停"} ${name}`} disabled={busyKeys.has(key)} onClick={() => { void run(key, () => onControl(job.id, canResume ? "resume" : "pause")); }}>{busyKeys.has(key) ? "正在提交…" : canResume ? "继续 / 重试" : "暂停"}</button> : null}
      {canPause || jobStage === "paused" || jobStage === "pausing" ? <button type="button" className="quiet-button" aria-label={`取消扫描 ${name}`} disabled={busyKeys.has(key)} title="停止本次扫描，保留已扫描的数据" onClick={() => { void run(key, () => onControl(job.id, "cancel")); }}>取消扫描</button> : null}
      {actionErrors[key] ? <p role="alert" className="index-progress__error">{actionErrors[key]}</p> : null}
    </article>;
  };
  return <div className={`index-progress index-progress--${presentation}`} onKeyDown={(event) => event.stopPropagation()}>
    <div className="index-progress__status-row">
      <div className="index-progress__summary" aria-label="索引进度摘要" role={refreshFailed || actionFailure ? "alert" : "status"}>
        <span className={`index-progress__indicator${refreshFailed || actionFailure || failedJobs ? " index-progress__indicator--error" : ""}`} aria-hidden="true" />
        <span className="index-progress__summary-label">{focusedJob ? <><span className="index-progress__job-name" title={nameOf(focusedJob)}>{nameOf(focusedJob)}</span><span> · {labelOf(focusedJob)} · {refreshLabel(refresh, focusedJob.id)}</span></> : compact ? null : allJobs.length ? "暂无后台索引任务" : "未开始扫描"}{jobs.length > 1 ? <span> · 共 {jobs.length} 个任务</span> : null}</span>
        {focusedJob && !compact ? (["metadata", "vectors", "ucs"] as const).map((key) => {
          const counts = progress?.[key];
          const total = counts && (key === "metadata" || planReady) ? counts.total : null;
          const label = { metadata: "提取", vectors: "向量", ucs: "UCS" }[key];
          return <span key={key} className="index-progress__stage-count" aria-label={`${stageLabels[key]}计数`}>{label} {counts ? counts.processed.toLocaleString() : "未知"} / {total === null ? "待确认" : total.toLocaleString()}{total === 0 ? "（无需处理）" : ""}</span>;
        }) : null}
        {failedJobs ? <span className="index-progress__error">任务有失败（{failedJobs}）</span> : null}
        {failure ? <span className="index-progress__error">状态更新失败：{failure}</span> : null}
        {actionFailure ? <span className="index-progress__error">操作失败：{actionFailure}</span> : null}
      </div>
      {presentation === "summary" ? <button type="button" className="index-progress__open" aria-label="后台索引进度" onClick={onOpen}>库与索引 <span aria-hidden="true">→</span></button> : null}
    </div>
    {presentation === "page" ? <section className="index-progress__panel" aria-label="后台索引任务">
      <header className="index-progress__heading"><h2>后台索引</h2></header>
      <p className="index-progress__hint">只更新素材库与 UCS 分类，不改变当前搜索、选择或试听。写入与复用分别计数；无内嵌信息、不支持提取并非失败。</p>
      {failure ? <p className="index-progress__error">{failure}</p> : null}
      {refreshFailed ? <div><button type="button" className="quiet-button" disabled={busyKeys.has("refresh")} onClick={() => { void run("refresh", onRefresh); }}>重试刷新状态</button>{actionErrors.refresh ? <p role="alert" className="index-progress__error">{actionErrors.refresh}</p> : null}</div> : null}
      <section className="index-progress__libraries" aria-label="补齐素材库信息"><h3>补齐素材库信息</h3><p className="index-progress__hint">仅对所选目录增量扫描；不会自动重扫全部素材库。</p>{libraries.map((library) => {
        const key = `library:${normalizedRoot(library.rootPath)}`;
        const libraryBusy = allJobs.some((job) => job.library_root && normalizedRoot(job.library_root) === normalizedRoot(library.rootPath) && (!stoppedStates.has(stageOf(job)) || busyKeys.has(`job:${job.id}`)));
        return <div key={library.id}><span title={library.rootPath}>{library.name}</span><button type="button" className="quiet-button" aria-label={`补齐信息 / 增量扫描 ${library.name}`} disabled={busyKeys.has(key) || libraryBusy || removingId === library.id} onClick={() => { void run(key, () => onScan(library)); }}>{busyKeys.has(key) ? "正在提交…" : "补齐信息 / 增量扫描"}</button>
          {onRemove && removingId !== library.id ? <button type="button" className="quiet-button" aria-label={`移除音效库 ${library.name}`} disabled={busyKeys.has(key)} onClick={() => setRemovingId(library.id)}>移除音效库</button> : null}
          {onRemove && removingId === library.id ? <div className="index-progress__remove-confirm" role="group" aria-label={`确认移除音效库 ${library.name}`}>
            <p>移除“{library.name}”的索引、向量及工作区关联，不会删除硬盘上的原始音频。该库素材的收藏、标签和播放列表关联也会移除，搜索历史保留。正在扫描时会先停止任务。</p>
            <button type="button" className="quiet-button" aria-label={`保留音效库 ${library.name}`} disabled={busyKeys.has(key)} onClick={() => setRemovingId(null)}>保留音效库</button>
            <button type="button" className="quiet-button" aria-label={`确认移除 ${library.name}`} disabled={busyKeys.has(key)} onClick={() => { void run(key, async () => { await onRemove(library); setRemovingId(null); }); }}>{busyKeys.has(key) ? "正在停止扫描并移除…" : "确认移除"}</button>
          </div> : null}
          {actionErrors[key] ? <p role="alert" className="index-progress__error">{actionErrors[key]}</p> : null}</div>;
      })}{!libraries.length ? <p className="index-progress__hint">添加素材库后可在此补齐信息。</p> : null}</section>
      {visibleJobs.map(renderJob)}
      {historyJobs.length ? <details className="index-progress__history" aria-label="历史任务">
        <summary>历史任务（{historyJobs.length}）</summary>
        {historyJobs.map(renderJob)}
      </details> : null}
    </section> : null}
  </div>;
}

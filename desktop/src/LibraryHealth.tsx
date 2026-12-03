import { useId, useRef, useState, type FormEvent } from "react";
import type { LibraryRecord } from "./contracts";
import type { DesktopApi } from "./lib/backend";
import { requestError } from "./lib/request-scheduling";
import "./styles/library-health.css";

type RootStatus = "reachable" | "offline" | "inconclusive";
type SourceStatus = "original" | "remapped" | "missing" | "inconclusive";

export interface LibraryHealthReport {
  library_id: string;
  after_id: number;
  next_after_id: number | null;
  root: { path: string; status: RootStatus };
  rows: {
    file_id: number;
    indexed_path: string;
    resolved_path: string | null;
    proposed_path: string | null;
    status: SourceStatus;
    reason: string | null;
    size_bytes: number;
    duration_ms: number | null;
  }[];
  counts: Record<SourceStatus, number>;
  probes: { used: number; limited: boolean };
  mapping: { original_root: string; replacement_root: string; status: RootStatus } | null;
  duplicates: {
    suspect_groups: number[][];
    exact_groups: number[][];
    hash: { requested: boolean; attempted: number; verified: number; eligible: number; limited: boolean };
  } | null;
}

export interface LibraryHealthProps {
  api: Pick<DesktopApi, "request">;
  libraries: readonly Pick<LibraryRecord, "id" | "name">[];
}

const rootLabels: Record<RootStatus, string> = {
  reachable: "根目录可达", offline: "根目录离线", inconclusive: "根目录未能确认",
};
const sourceLabels: Record<SourceStatus, string> = {
  original: "原路径存在", remapped: "映射路径存在", missing: "确认缺失", inconclusive: "未能确认",
};

function DuplicateGroups({ title, groups, paths }: { title: string; groups: number[][]; paths: Map<number, string> }) {
  if (!groups.length) return <p>{title}</p>;
  return <details className="library-health__groups">
    <summary>{title}</summary>
    <ol>
      {groups.map((group) => <li key={group[0]}><ul>
        {group.map((id) => <li key={id}>{paths.get(id) ?? `#${id}`}</li>)}
      </ul></li>)}
    </ol>
  </details>;
}

function Report({ report }: { report: LibraryHealthReport }) {
  const { mapping, duplicates } = report;
  const labels = mapping ? { ...sourceLabels, remapped: "预演路径存在", missing: "预演路径缺失" } : sourceLabels;
  const paths = new Map(report.rows.map((row) => [row.file_id, row.resolved_path ?? row.indexed_path]));
  return <>
    <div className="library-health__roots">
      <div><strong data-status={report.root.status}>{rootLabels[report.root.status]}</strong><span>{report.root.path}</span></div>
      {mapping && <div><strong data-status={mapping.status}>{rootLabels[mapping.status].replace("根目录", "替代根目录")}</strong><span>{mapping.replacement_root}</span></div>}
    </div>
    {report.probes.limited && <p role="status">本页检查未完成</p>}
    <dl className="library-health__counts">
      {(Object.keys(labels) as SourceStatus[]).filter((status) => !mapping || status !== "original").map((status) =>
        <div key={status} data-status={status}><dt>{labels[status]}</dt><dd>{report.counts[status]}</dd></div>)}
    </dl>
    {duplicates && <div className="library-health__duplicates">
      <DuplicateGroups title={`疑似重复 · ${duplicates.suspect_groups.length} 组`} groups={duplicates.suspect_groups} paths={paths} />
      <DuplicateGroups title={duplicates.hash.requested ? `精确重复 · ${duplicates.exact_groups.length} 组` : "精确重复 · 未验证"}
        groups={duplicates.exact_groups} paths={paths} />
      {duplicates.hash.requested && <p>
        本页原路径已验证 {duplicates.hash.verified}/{duplicates.hash.eligible}
        {duplicates.hash.limited ? "（达到检查上限）" : ""}
      </p>}
    </div>}
    {report.rows.length ? <div className="library-health__results">
      <table aria-label="本页素材路径">
        <thead><tr><th scope="col">索引路径</th><th scope="col">状态</th></tr></thead>
        <tbody>{report.rows.map((row) => <tr key={row.file_id}>
          <td>{row.indexed_path}
            {(row.proposed_path ?? (row.status === "remapped" ? row.resolved_path : null)) &&
              <span className="library-health__resolved">{row.proposed_path ?? row.resolved_path}</span>}
          </td>
          <td data-status={row.status}>{labels[row.status]}</td>
        </tr>)}</tbody>
      </table>
    </div> : <p>本页没有索引记录</p>}
  </>;
}

function LibraryHealthPage({ api, libraryId }: { api: LibraryHealthProps["api"]; libraryId: string }) {
  const targetId = useId();
  const [target, setTarget] = useState("");
  const [result, setResult] = useState<{ report: LibraryHealthReport; cursors: number[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const pending = useRef(false);

  async function run(cursors: number[], replacement?: string, exact = false) {
    if (!api.request || pending.current) return;
    pending.current = true;
    setBusy(true);
    setError("");
    const params = { library_id: libraryId, after_id: cursors[cursors.length - 1] };
    try {
      const report = replacement
        ? await api.request<LibraryHealthReport>("preview_library_mapping", { ...params, replacement_root: replacement })
        : await api.request<LibraryHealthReport>("library_health", exact ? { ...params, verify_exact: true } : params);
      setResult({ report, cursors });
    } catch (reason) {
      setError(requestError(reason).message);
    } finally {
      pending.current = false;
      setBusy(false);
    }
  }

  function preview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (target.trim()) void run([0], target.trim());
  }

  const disabled = !api.request || busy;
  const report = result?.report;
  const mappingTarget = report?.mapping?.replacement_root;
  const next = report?.next_after_id ?? null;
  return <div className="library-health__panel" aria-busy={busy}>
    <button type="button" disabled={disabled} onClick={() => void run([0])}>检查素材库</button>
    <form onSubmit={preview} className="library-health__form">
      <label htmlFor={targetId}>替代根目录</label>
      <input id={targetId} value={target} maxLength={4096} spellCheck={false} disabled={disabled}
        onChange={(event) => setTarget(event.target.value)} />
      <button type="submit" disabled={disabled || !target.trim()}>预演映射</button>
    </form>
    {!api.request && <p role="status">素材库检查不可用</p>}
    {busy && <p role="status">正在检查本页</p>}
    {error && <p role="alert">{error}</p>}
    {result && <>
      <div className="library-health__toolbar">
        <h4>{mappingTarget ? "映射预演（只读）" : "检查报告"}</h4>
        {!mappingTarget && <button type="button" disabled={disabled} onClick={() => void run(result.cursors, undefined, true)}>
          验证本页精确重复
        </button>}
      </div>
      <Report report={result.report} />
      <nav className="library-health__pagination" aria-label="素材库报告分页">
        <button type="button" disabled={disabled || result.cursors.length < 2}
          onClick={() => void run(result.cursors.slice(0, -1), mappingTarget)}>上一页</button>
        <span>第 {result.cursors.length} 页</span>
        <button type="button" disabled={disabled || next === null}
          onClick={() => { if (next !== null) void run([...result.cursors, next], mappingTarget); }}>下一页</button>
      </nav>
    </>}
  </div>;
}

export default function LibraryHealth({ api, libraries }: LibraryHealthProps) {
  const selectId = useId();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const libraryId = libraries.find((library) => library.id === selectedId)?.id ?? libraries[0]?.id;
  return <section className="library-health" aria-label="素材库健康检查">
    <h3>素材库健康检查</h3>
    {libraryId ? <>
      <div className="library-health__selection">
        <label htmlFor={selectId}>素材库</label>
        <select id={selectId} value={libraryId} onChange={(event) => setSelectedId(event.target.value)}>
          {libraries.map((library) => <option key={library.id} value={library.id}>{library.name}</option>)}
        </select>
      </div>
      <LibraryHealthPage key={libraryId} api={api} libraryId={libraryId} />
    </> : <p>没有已注册的素材库</p>}
  </section>;
}

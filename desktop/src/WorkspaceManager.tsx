import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import type { LibraryRecord } from "./contracts";
import type { LibraryWorkspace, SaveWorkspaceInput, WorkspaceState } from "./library-workspaces";
import "./styles/library-workspaces.css";

export type WorkspaceActionResult = void | Promise<WorkspaceState | void>;

export interface WorkspaceManagerProps {
  state: WorkspaceState;
  libraries: readonly LibraryRecord[];
  busy: boolean;
  error: string | null;
  onSave: (input: SaveWorkspaceInput) => WorkspaceActionResult;
  onDelete: (workspaceId: string) => WorkspaceActionResult;
  onSelect: (workspaceId: string | null) => WorkspaceActionResult;
  onRetry: () => WorkspaceActionResult;
}

function workspaceDraft(group: LibraryWorkspace | undefined, sourceId: string | null) {
  return { sourceId, id: group?.id, name: group?.name ?? "", libraryIds: [...(group?.libraryIds ?? [])], dirty: false };
}

export default function WorkspaceManager({ state, libraries, busy, error, onSave, onDelete, onSelect, onRetry }: WorkspaceManagerProps) {
  const activeGroup = state.workspaces.find((group) => group.id === state.activeId);
  const [draft, setDraft] = useState(() => workspaceDraft(activeGroup, state.activeId));
  const [localBusy, setLocalBusy] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);
  const pending = useRef(false);
  const mounted = useRef(true);
  const nameId = useId();
  const emptyHintId = useId();
  const deleteHintId = useId();
  const disabled = busy || localBusy;
  if (draft.sourceId !== state.activeId) setDraft(workspaceDraft(activeGroup, state.activeId));
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  useEffect(() => {
    setDraft((current) => current.id && current.id === activeGroup?.id && !current.dirty ? workspaceDraft(activeGroup, state.activeId) : current);
  }, [activeGroup, state.activeId]);
  const run = async (action: () => WorkspaceActionResult, completed?: (response: WorkspaceState | void) => void) => {
    if (busy || pending.current) return;
    pending.current = true;
    setLocalBusy(true);
    setLocalError(null);
    try {
      const response = await action();
      if (mounted.current) completed?.(response);
    } catch (reason) {
      if (mounted.current) setLocalError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      pending.current = false;
      if (mounted.current) setLocalBusy(false);
    }
  };
  const save = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!draft.name.trim()) return;
    const submitted = draft;
    void run(() => onSave({ ...(submitted.id === undefined ? {} : { id: submitted.id }), name: submitted.name.trim(), library_ids: [...submitted.libraryIds] }), (response) => {
      setDraft((current) => {
        if (current !== submitted) return current;
        if (!submitted.id) return workspaceDraft(undefined, current.sourceId);
        const saved = response?.workspaces.find((group) => group.id === submitted.id);
        return saved ? workspaceDraft(saved, current.sourceId) : { ...current, name: current.name.trim(), dirty: false };
      });
    });
  };
  const knownIds = new Set(libraries.map((library) => library.id));
  const missingIds = draft.libraryIds.filter((libraryId) => !knownIds.has(libraryId));
  const choices = [...libraries.map((library) => ({ id: library.id, name: library.name, missing: false })), ...missingIds.map((id) => ({ id, name: `缺失素材库（${id}）`, missing: true }))];
  const displayedError = localError ?? error;
  return <section className="library-workspaces" aria-label="工作区管理" aria-busy={disabled}>
    <header className="library-workspaces__heading">
      <div><h2>工作区（{state.workspaces.length}）</h2><p>按项目组合已有素材库，不复制音频，也不重新扫描。</p></div>
      <button type="button" disabled={disabled} onClick={() => setDraft(workspaceDraft(undefined, state.activeId))}>新建工作区</button>
    </header>
    {displayedError ? <div className="library-workspaces__error" role="alert"><span>{displayedError}</span><button type="button" disabled={disabled} onClick={() => { void run(onRetry); }}>重试读取工作区</button></div> : null}
    <div className="library-workspaces__layout">
      <div className="library-workspaces__groups" role="group" aria-label="工作区列表">
        <button type="button" aria-pressed={state.activeId === null} disabled={disabled} onClick={() => { void run(() => onSelect(null)); }}>全部素材库</button>
        {state.workspaces.map((group) => {
          const missingCount = group.libraryIds.filter((libraryId) => !knownIds.has(libraryId)).length;
          return <div key={group.id} className="library-workspaces__group"><button type="button" aria-label={`选择工作区 ${group.name}`} aria-pressed={state.activeId === group.id} disabled={disabled} onClick={() => { void run(() => onSelect(group.id)); }}>
            <strong>{group.name}</strong><small>{group.libraryIds.length} 个素材库{missingCount ? ` · ${missingCount} 个缺失` : ""}</small>
          </button>{missingCount ? <button type="button" aria-label={`编辑工作区 ${group.name}`} disabled={disabled} onClick={() => setDraft(workspaceDraft(group, state.activeId))}>修复分组</button> : null}</div>;
        })}
        {!state.workspaces.length ? <p>还没有工作区，可以在右侧创建。</p> : null}
      </div>
      <form className="library-workspaces__editor" aria-label="工作区编辑器" onSubmit={save}>
        <div className="library-workspaces__editor-heading"><h3>{draft.id ? "编辑工作区" : "创建工作区"}</h3>{!draft.id && activeGroup ? <button type="button" disabled={disabled} onClick={() => setDraft(workspaceDraft(activeGroup, state.activeId))}>编辑当前工作区</button> : null}</div>
        <label htmlFor={nameId}>工作区名称</label>
        <input id={nameId} type="text" required value={draft.name} onChange={(event) => setDraft({ ...draft, name: event.target.value, dirty: true })} />
        <fieldset aria-describedby={emptyHintId}>
          <legend>包含的素材库（{draft.libraryIds.length}）</legend>
          {!libraries.length ? <p>尚无素材库，仍可创建空工作区。</p> : null}
          <div className="library-workspaces__choices">{choices.map((choice) => <label key={choice.id} className={choice.missing ? "library-workspaces__missing" : undefined}>
            <input type="checkbox" checked={draft.libraryIds.includes(choice.id)} onChange={(event) => setDraft({ ...draft, dirty: true, libraryIds: event.target.checked ? [...draft.libraryIds, choice.id] : draft.libraryIds.filter((libraryId) => libraryId !== choice.id) })} />
            <span>{choice.name}</span>
          </label>)}</div>
        </fieldset>
        <p id={emptyHintId} className={!draft.libraryIds.length ? "library-workspaces__empty" : undefined}>{!draft.libraryIds.length ? "未选择素材库：这是空工作区，搜索结果为 0，不会搜索全部素材库。" : "只搜索勾选的素材库；请取消缺失素材库的勾选，再保存修复分组。"}</p>
        <div className="library-workspaces__actions">
          <button type="submit" className="library-workspaces__primary" disabled={disabled || !draft.name.trim()}>{draft.id ? "保存工作区" : "创建工作区"}</button>
          {draft.id ? <button type="button" className="library-workspaces__delete" aria-describedby={deleteHintId} disabled={disabled} onClick={() => { const id = draft.id!; void run(() => onDelete(id), () => setDraft((current) => current.id === id ? workspaceDraft(undefined, current.sourceId) : current)); }}>删除工作区</button> : null}
          {disabled ? <span role="status">正在处理工作区…</span> : null}
        </div>
        <p id={deleteHintId}>仅删除工作区分组，不会删除音频文件或素材库。</p>
      </form>
    </div>
  </section>;
}

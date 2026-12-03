import { useState, type FormEvent } from "react";
import type { AudioFileRecord } from "./contracts";
import "./styles/selection-notes.css";

const storageKey = "sfx-desk.selection-notes.v1";
const roles = { attack: "音头", body: "主体", tail: "尾音", transition: "过渡", other: "其他" };
type Role = keyof typeof roles;
type Note = { id: number; path: string; query: string; role: Role; reason: string; updated: number };

const isNote = (value: unknown): value is Note => {
  if (typeof value !== "object" || value === null) return false;
  const note = value as Partial<Note>;
  return Number.isSafeInteger(note.id) && typeof note.path === "string" && !!note.path
    && typeof note.query === "string" && typeof note.role === "string" && Object.hasOwn(roles, note.role)
    && typeof note.reason === "string" && !!note.reason.trim() && note.reason.length <= 240
    && Number.isFinite(note.updated);
};
const loadNotes = (): Note[] => {
  try {
    const raw: unknown = JSON.parse(localStorage.getItem(storageKey) ?? "[]");
    return Array.isArray(raw) ? raw.filter(isNote).slice(0, 1000) : [];
  } catch {
    return [];
  }
};
const subject = (item: Pick<AudioFileRecord, "id" | "path">) => JSON.stringify([item.id, item.path]);
const normalizeQuery = (query: string) => query.trim().replace(/\s+/g, " ").toLowerCase().slice(0, 300);

function RolePicker({ label, value, onChange }: { label: string; value: Role; onChange: (role: Role) => void }) {
  return (
    <select aria-label={label} value={value} onChange={(event) => onChange(event.target.value as Role)}>
      {Object.entries(roles).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
    </select>
  );
}

function NoteForm({ onSave }: { onSave: (role: Role, message: string) => boolean }) {
  const [reason, setReason] = useState("");
  const [role, setRole] = useState<Role>("attack");
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (reason.trim() && onSave(role, reason.trim())) setReason("");
  };
  return (
    <form className="selection-note-form" onSubmit={submit}>
      <RolePicker label="素材用途" value={role} onChange={setRole} />
      <input aria-label="选材理由" placeholder="选材理由" value={reason} maxLength={240} onChange={(event) => setReason(event.target.value)} />
      <button type="submit" className="quiet-button" disabled={!reason.trim()}>记下选材</button>
    </form>
  );
}

export default function SelectionNotes({ selected, candidates, query, onAudition }: {
  selected: AudioFileRecord | null;
  candidates: readonly AudioFileRecord[];
  query: string;
  onAudition: (file: AudioFileRecord) => void;
}) {
  const [notes, setNotes] = useState(loadNotes);
  const [role, setRole] = useState<Role>("attack");
  const [result, setResult] = useState<{ text: string; ok: boolean } | null>(null);
  const queryKey = normalizeQuery(query);
  const matches = new Map(candidates.map((candidate) => [subject(candidate), candidate]));
  const distinct = new Map<string, Note>();
  for (const note of notes.filter((note) => note.role === role && matches.has(subject(note)))
    .sort((a, b) => Number(b.query === queryKey) - Number(a.query === queryKey) || b.updated - a.updated)) {
    if (!distinct.has(subject(note))) distinct.set(subject(note), note);
    if (distinct.size === 5) break;
  }
  const save = (roleUsed: Role, reason: string) => {
    if (!selected) return false;
    const note: Note = { id: selected.id, path: selected.path, query: queryKey, role: roleUsed, reason, updated: Date.now() };
    const next = [note, ...notes.filter((previous) =>
      subject(previous) !== subject(note) || previous.role !== roleUsed || previous.query !== queryKey)].slice(0, 1000);
    try {
      localStorage.setItem(storageKey, JSON.stringify(next));
      setNotes(next);
      setRole(roleUsed);
      setResult({ ok: true, text: `已记下：${selected.fileName} · ${roles[roleUsed]}` });
      return true;
    } catch {
      setResult({ ok: false, text: "未能保存选材笔记，请检查本地配置存储。" });
      return false;
    }
  };
  return (
    <div className="selection-notes">
      {selected && <NoteForm key={subject(selected)} onSave={save} />}
      {result && <span role={result.ok ? "status" : "alert"}>{result.text}</span>}
      <section aria-label="按用途推荐" className="selection-note-suggestions">
        <h3>按用途推荐</h3>
        <RolePicker label="推荐用途" value={role} onChange={setRole} />
        {distinct.size > 0 ? (
          <ul>
            {[...distinct].map(([key, note]) => {
              const candidate = matches.get(key)!;
              return <li key={key}><button className="quiet-button" aria-label={`试听 ${candidate.fileName}`} onClick={() => onAudition(candidate)}>{candidate.fileName}</button><span>{note.reason}</span></li>;
            })}
          </ul>
        ) : <span className="selection-notes-empty">当前结果暂无此类选材笔记</span>}
      </section>
    </div>
  );
}

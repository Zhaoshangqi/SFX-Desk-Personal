import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { DesktopApi } from "./lib/backend";

interface MetadataEditorProps {
  api: DesktopApi; fileId: number; fileIds: number[]; refreshVersion: number; onChanged(): Promise<void>;
}

export default function MetadataEditor(props: MetadataEditorProps) {
  const [owner, setOwner] = useState({ api: props.api, fileId: props.fileId, generation: 0 });
  if (owner.api !== props.api || owner.fileId !== props.fileId) setOwner({ api: props.api, fileId: props.fileId, generation: owner.generation + 1 });
  return <MetadataEditorLifetime key={owner.generation} {...props} />;
}

function MetadataEditorLifetime({ api, fileId, fileIds, refreshVersion, onChanged }: MetadataEditorProps) {
  const [tags, setTags] = useState<string[]>([]);
  const [draft, setDraft] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [readError, setReadError] = useState("");
  const [readRetry, setReadRetry] = useState(0);
  const [notice, setNotice] = useState("");
  const [ready, setReady] = useState(false);
  const noteDirty = useRef(false);
  const noteRevision = useRef(0);
  const writePending = useRef(false);
  const lifetime = useRef<object | null>(null);
  useLayoutEffect(() => {
    const token = {};
    lifetime.current = token;
    return () => { if (lifetime.current === token) lifetime.current = null; };
  }, []);
  useEffect(() => {
    let active = true;
    const token = lifetime.current;
    const revision = noteRevision.current;
    const ownsRead = () => active && token !== null && lifetime.current === token;
    setReadError(""); setNotice("");
    void api.request!<{ tags?: string[]; favoriteNote?: string }>("detail", { file_id: fileId }).then((detail) => {
      if (ownsRead()) {
        setTags(detail.tags || []);
        if (!noteDirty.current && revision === noteRevision.current) setNote(detail.favoriteNote || "");
        setReady(true);
      }
    }).catch((reason) => { if (ownsRead()) setReadError(String(reason)); });
    return () => { active = false; };
  }, [api, fileId, refreshVersion, readRetry]);
  const update = async (params: Record<string, unknown>) => {
    const token = lifetime.current;
    const ownsWrite = () => token !== null && lifetime.current === token;
    if (!ownsWrite() || !ready || writePending.current || !fileIds.length) return;
    const targetIds = [...fileIds];
    const revision = noteRevision.current;
    writePending.current = true;
    setBusy(true); setError("");
    try {
      await api.request!("batch_annotate", { ...params, file_ids: targetIds });
      if (!ownsWrite()) return;
      if (params.note !== undefined && revision === noteRevision.current) { noteDirty.current = false; noteRevision.current++; }
      await onChanged();
      if (!ownsWrite()) return;
      setNotice(`已更新 ${targetIds.length} 个素材的个人记录`);
      setDraft("");
    } catch (reason) { if (ownsWrite()) setError(String(reason)); }
    finally { if (ownsWrite()) { writePending.current = false; setBusy(false); } }
  };
  const values = draft.split(/[,，;；\n]/).map((tag) => tag.trim()).filter(Boolean);
  const disabled = busy || !ready;
  return <section className="metadata-editor" aria-label="标签与收藏备注">
    <h3>标签与收藏备注</h3><small>操作作用于 {fileIds.length} 个{fileIds.length > 1 ? "勾选素材" : "素材"}；仅保存到个人数据库。</small>
    <p className="tag-chips">{tags.length ? tags.map((tag) => <span key={tag}>{tag}</span>) : "当前详情素材尚无标签"}</p>
    {!ready && !readError ? <small role="status">正在读取当前素材的个人记录…</small> : null}
    <label>批量标签<input aria-label="批量标签" disabled={disabled} placeholder="金属, 大招, 近景" maxLength={4000} value={draft} onChange={(event) => setDraft(event.target.value)} /></label>
    <div className="organization-actions"><button className="quiet-button" disabled={disabled || !values.length || !fileIds.length} onClick={() => { void update({ add_tags: values }); }}>添加标签</button><button className="quiet-button" disabled={disabled || !values.length || !fileIds.length} onClick={() => { void update({ remove_tags: values }); }}>移除标签</button></div>
    <label>收藏备注<textarea aria-label="收藏备注" disabled={disabled} maxLength={2000} value={note} onChange={(event) => { noteDirty.current = true; noteRevision.current++; setNote(event.target.value); }} /></label>
    <div className="organization-actions"><button className="quiet-button" disabled={disabled || !fileIds.length} onClick={() => { void update({ favorite: true, note }); }}>收藏并保存备注</button><button className="quiet-button" disabled={disabled || !fileIds.length} onClick={() => { void update({ favorite: false }); }}>取消所选收藏</button></div>
    {readError ? <div><p role="alert" className="error-banner">{readError}</p><button type="button" className="quiet-button" disabled={busy} onClick={() => setReadRetry((revision) => revision + 1)}>重试读取素材记录</button></div> : null}
    {error ? <p role="alert" className="error-banner">{error}</p> : null}{notice ? <small role="status" className="success-banner">{notice}</small> : null}
  </section>;
}

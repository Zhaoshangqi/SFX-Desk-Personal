import { useEffect, useRef, useState } from "react";
import type { AudioFileRecord, LibraryRecord } from "./contracts";
import type { DesktopApi } from "./lib/backend";
import MetadataEditor from "./MetadataEditor";
import BackupPanel from "./BackupPanel";
import { acceptedTransferAction, transferOutcomeMessage } from "./transfer-model";
import { collectionTree, type Collection, type OrganizationSummary, type PlaylistPage, type SearchOptions } from "./organization-model";
import { retrievalPolicyLabel } from "./search-model";
import "./styles/organization.css";

interface Props {
  api: DesktopApi; visible: boolean; data: OrganizationSummary; libraries: LibraryRecord[];
  selected: AudioFileRecord | null; refreshVersion: number; onChanged(): Promise<void>;
  onSelect(file: AudioFileRecord): void; onSearch(options: SearchOptions): void; onStudio(files: AudioFileRecord[]): void;
}

export default function Organizer({ api, visible, data, libraries, selected, refreshVersion, onChanged, onSelect, onSearch, onStudio }: Props) {
  const [collectionId, setCollectionId] = useState("");
  const [page, setPage] = useState<PlaylistPage | null>(null);
  const [offset, setOffset] = useState(0);
  const [checked, setChecked] = useState<Set<number>>(new Set());
  const [draftId, setDraftId] = useState<string | null>(null);
  const [draftRevision, setDraftRevision] = useState(0);
  const [draftKind, setDraftKind] = useState<"folder" | "playlist">("playlist");
  const [draftName, setDraftName] = useState("");
  const [draftDescription, setDraftDescription] = useState("");
  const [draftParent, setDraftParent] = useState("");
  const [deleteArmed, setDeleteArmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const mutationPending = useRef(false);
  const transferPending = useRef(false);
  const cancelTransfer = useRef<(() => void) | undefined>(undefined);
  useEffect(() => () => cancelTransfer.current?.(), [api, visible, collectionId]);
  const current = data.collections.find((item) => item.id === collectionId);
  const draft = data.collections.find((item) => item.id === draftId);
  const tree = collectionTree(data.collections);
  const request = api.request!;
  const transferFiles = async (fileIds: number[], clipboard: boolean) => {
    if (!api.transferFiles || !fileIds.length || transferPending.current) return;
    transferPending.current = true;
    setError(""); setNotice("");
    try {
      const operation = api.transferFiles(fileIds, clipboard);
      cancelTransfer.current = operation.cancelBeforeStart;
      const result = await operation;
      cancelTransfer.current = undefined;
      transferPending.current = false;
      setNotice(transferOutcomeMessage(result));
      const action = acceptedTransferAction(result, clipboard);
      if (action) void Promise.resolve().then(() => request("record_interaction", { file_ids: fileIds, action }))
        .then(() => onChanged()).catch((reason) => setError(`传输已确认，但最近使用记录未更新：${String(reason)}`));
    } catch (reason) { setError(String(reason)); }
    finally { cancelTransfer.current = undefined; transferPending.current = false; }
  };

  useEffect(() => {
    let active = true;
    setPage(null);
    if (!current || current.kind !== "playlist") { setLoading(false); return; }
    setLoading(true);
    void request<PlaylistPage>("playlist_items", { collection_id: current.id, offset }).then((value) => {
      if (active) { setPage(value); setChecked((previous) => new Set([...previous].filter((fileId) => value.items.some((item) => item.id === fileId)))); }
    }).catch((reason) => { if (active) setError(String(reason)); }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [request, current?.id, current?.revision, offset, refreshVersion]);

  const mutate = async <Result,>(method: string, params: Record<string, unknown>): Promise<Result | undefined> => {
    if (mutationPending.current) return;
    mutationPending.current = true;
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await request<Result>(method, params);
      await onChanged();
      setNotice("个人记录已保存，原音频未修改");
      return result;
    } catch (reason) { setError(String(reason)); }
    finally { mutationPending.current = false; setBusy(false); }
  };
  const selectCollection = (item: Collection) => {
    setCollectionId(item.id); setOffset(0); setChecked(new Set()); setDeleteArmed(false);
    setDraftId(item.id); setDraftRevision(item.revision); setDraftKind(item.kind); setDraftName(item.name); setDraftDescription(item.description); setDraftParent(item.parent_id || "");
  };
  const newCollection = (kind: "folder" | "playlist") => {
    setDraftId(null); setDraftRevision(0); setDraftKind(kind); setDraftName(""); setDraftDescription(""); setDeleteArmed(false);
    setDraftParent(current?.kind === "folder" ? current.id : current?.parent_id || "");
  };
  const saveCollection = async () => {
    const result = await mutate<Collection>("save_collection", { collection_id: draftId, name: draftName, kind: draftKind, description: draftDescription, parent_id: draftParent || null, expected_revision: draftRevision });
    if (result) selectCollection(result);
  };
  const listFiles = page?.collection.id === collectionId ? page.items : [];
  const selectedFiles = checked.size ? listFiles.filter((file) => checked.has(file.id)) : selected && listFiles.some((file) => file.id === selected.id) ? [selected] : [];
  const editPlaylist = async (params: Record<string, unknown>) => {
    if (!loading && current?.kind === "playlist" && page?.collection.id === current.id) await mutate("edit_playlist", { collection_id: current.id, expected_revision: page.collection.revision, ...params });
  };
  const search = (filters: SearchOptions["filters"]) => onSearch({ query: "", mode: "hybrid", filters, sort: "relevance" });
  const reorderCollection = async (source: string, target: Collection) => {
    const moving = data.collections.find((item) => item.id === source);
    if (!moving || moving.id === target.id) return;
    if ((moving.parent_id || null) !== (target.parent_id || null)) { setError("跨文件夹移动请在右侧选择新的上级文件夹"); return; }
    const ordered = data.collections.filter((item) => (item.parent_id || null) === (target.parent_id || null)).sort((first, second) => first.position - second.position).map((item) => item.id).filter((id) => id !== source);
    ordered.splice(ordered.indexOf(target.id), 0, source);
    await mutate("reorder_collections", { parent_id: target.parent_id || null, ordered_ids: ordered });
  };

  return <main className="organization-workspace" style={{ display: visible ? undefined : "none" }}>
    <fieldset disabled={busy} style={{ display: "contents", border: 0, padding: 0, margin: 0 }}>
    <header className="organization-heading"><div><p className="eyebrow">PERSONAL COLLECTIONS</p><h1>素材管理</h1><small>文件夹和播放列表只保存引用，不移动或删除音频。</small></div><div className="organization-actions"><button className="quiet-button" onClick={() => newCollection("folder")}>新建文件夹</button><button className="quiet-button" onClick={() => newCollection("playlist")}>新建播放列表</button><button className="quiet-button" onClick={() => { void onChanged().catch((reason) => setError(String(reason))); }}>刷新记录</button></div></header>
    {error ? <p role="alert" className="error-banner">{error}</p> : null}{notice ? <small role="status" className="success-banner">{notice}</small> : null}
    <div className="organization-grid">
      <aside className="organization-tree" aria-label="个人素材分类">
        <h2>文件夹与播放列表</h2>{!tree.length ? <p className="organization-hint">创建列表后，可从搜索工作台批量加入素材。</p> : null}
        {tree.map(({ item, depth }) => <button key={item.id} className={`collection-node ${collectionId === item.id ? "collection-node--active" : ""}`} style={{ paddingLeft: 10 + Math.min(depth, 10) * 12 }} aria-label={`打开 ${item.name}`} onClick={() => selectCollection(item)} draggable onDragStart={(event) => { event.dataTransfer.setData("application/x-sfx-collection", item.id); event.dataTransfer.effectAllowed = "move"; }} onDragOver={(event) => { if (event.dataTransfer.types.includes("application/x-sfx-collection")) event.preventDefault(); }} onDrop={(event) => { event.preventDefault(); void reorderCollection(event.dataTransfer.getData("application/x-sfx-collection"), item); }}><span>{item.kind === "folder" ? "▸" : "≡"}</span><strong>{item.name}</strong>{item.kind === "playlist" ? <small>{item.itemCount || 0}</small> : null}</button>)}
        <h2>标签</h2><div className="tag-chips">{data.tags.map((item) => <button key={item.tag} onClick={() => search({ tag: item.tag })}>{item.tag} <small>{item.count}</small></button>)}</div>
        <h2>音效库</h2>{libraries.map((library) => <div className="organization-library" key={library.id}><button className="quiet-button" aria-label={`${data.favoriteLibraries.includes(library.id) ? "取消库收藏" : "收藏库"} ${library.name}`} onClick={() => { void mutate("favorite_library", { library_id: library.id, favorite: !data.favoriteLibraries.includes(library.id) }); }}>{data.favoriteLibraries.includes(library.id) ? "★" : "☆"}</button><button onClick={() => search({ libraryId: library.id })}>{library.name}</button></div>)}
      </aside>
      <section className="organization-content" aria-label="播放列表内容">
        <BackupPanel api={api} onChanged={onChanged} />
        <div className="organization-section-heading"><h2>{current?.name || "最近使用与保存搜索"}</h2>{current?.kind === "playlist" ? <span>{page?.total ?? current.itemCount ?? 0} 个素材</span> : null}</div>
        {current?.description ? <p className="organization-hint">{current.description}</p> : null}
        {current?.kind === "playlist" ? <>
          <div className="organization-actions"><button className="quiet-button" onClick={() => search({ playlistId: current.id })}>在搜索中打开</button><button className="quiet-button" disabled={!selectedFiles.length} onClick={() => onStudio(selectedFiles)}>加入分层</button><button className="quiet-button" disabled={busy || !selectedFiles.length} onClick={() => { void editPlaylist({ remove_ids: selectedFiles.map((file) => file.id) }); }}>从列表移除</button><button className="quiet-button" disabled={!selectedFiles.length || busy} onClick={() => { void api.chooseExport?.().then(async (destination) => { if (destination) await mutate("export", { file_ids: selectedFiles.map((file) => file.id), destination }); }).catch((reason) => setError(String(reason))); }}>导出所选</button><button className="quiet-button" disabled={!selectedFiles.length || !api.transferFiles} onClick={() => { void transferFiles(selectedFiles.map((file) => file.id), true); }}>复制文件</button></div>
          {loading ? <p role="status">正在读取列表…</p> : null}
          {!loading && !listFiles.length ? <p className="organization-empty">列表为空。在搜索结果中选择素材，再使用“加入列表”。</p> : null}
          <div role="list" aria-label="列表素材">{listFiles.map((file, index) => <div role="listitem" className="playlist-row" key={file.id} onDragOver={(event) => { if (event.dataTransfer.types.includes("application/x-sfx-playlist-item")) event.preventDefault(); }} onDrop={(event) => { event.preventDefault(); const moving = Number(event.dataTransfer.getData("application/x-sfx-playlist-item")); if (Number.isInteger(moving) && moving > 0) void editPlaylist({ move_id: moving, before_id: file.id }); }}>
            <input type="checkbox" aria-label={`勾选列表素材 ${file.fileName}`} checked={checked.has(file.id)} onChange={() => setChecked((values) => { const next = new Set(values); if (next.has(file.id)) next.delete(file.id); else next.add(file.id); return next; })} />
            <span className="playlist-grip" draggable aria-label={`拖动排序 ${file.fileName}`} onDragStart={(event) => { event.dataTransfer.setData("application/x-sfx-playlist-item", String(file.id)); event.dataTransfer.effectAllowed = "move"; }}>⋮⋮</span>
            <button className={`playlist-file ${selected?.id === file.id ? "playlist-file--selected" : ""}`} aria-label={`选择 ${file.fileName}`} onClick={() => onSelect(file)} draggable={Boolean(api.transferFiles) && file.available !== false} onDragStart={(event) => { event.preventDefault(); void transferFiles(checked.has(file.id) ? [...checked] : [file.id], false); }}><strong>{file.fileName}</strong><small>{file.available === false ? "素材暂不可达 · 引用已保留" : file.description || file.parentPath}</small></button>
            <div className="playlist-move"><button aria-label={`上移 ${file.fileName}`} disabled={busy || index === 0} onClick={() => { void editPlaylist({ move_id: file.id, before_id: listFiles[index - 1].id }); }}>↑</button><button aria-label={`下移 ${file.fileName}`} disabled={busy || index === listFiles.length - 1} onClick={() => { void editPlaylist({ move_id: listFiles[index + 1].id, before_id: file.id }); }}>↓</button></div>
          </div>)}</div>
          <div className="organization-actions">{offset > 0 ? <button className="quiet-button" onClick={() => setOffset(Math.max(0, offset - 200))}>上一页</button> : null}{page?.hasMore ? <button className="quiet-button" onClick={() => setOffset(offset + 200)}>下一页</button> : null}</div>
        </> : current?.kind === "folder" ? <div className="organization-folder-children">{data.collections.filter((item) => item.parent_id === current.id).map((item) => <button className="quiet-button" key={item.id} onClick={() => selectCollection(item)}>{item.kind === "folder" ? "文件夹" : "播放列表"} · {item.name}</button>)}</div> : null}
        <details className="organization-history" open={!current}><summary>保存的搜索</summary>{data.savedSearches.length ? data.savedSearches.map((saved) => <div className="saved-search-row" key={saved.name}><button onClick={() => onSearch(saved.options)}><strong>{saved.name}</strong><small>{saved.options.query || "全部素材 / 筛选浏览"} · {retrievalPolicyLabel(saved.options.retrievalPolicy)}</small></button><button className="quiet-button" aria-label={`删除保存搜索 ${saved.name}`} onClick={() => { void mutate("delete_search", { name: saved.name }); }}>移除</button></div>) : <p className="organization-hint">在搜索工作台执行查询后，可以为这次搜索命名保存。</p>}</details>
        <details className="organization-history"><summary>搜索历史</summary>{data.searchHistory.map((entry) => <button className="history-entry" key={entry.receiptId ?? entry.usedAt} onClick={() => onSearch(entry.options)}><strong>{entry.options.query || "相似音效"}</strong><small>{entry.options.mode} · {retrievalPolicyLabel(entry.options.retrievalPolicy)} · {new Date(entry.usedAt).toLocaleString()}</small>{entry.historyState === "pending" ? <small>已持久化排队 · 待写入历史</small> : entry.historyState === "failed" ? <small>写入失败 · 已保留，可重试</small> : null}</button>)}</details>
        <details className="organization-history"><summary>最近播放 / 复制 / 导出</summary>{data.recent.map((entry, index) => <button className="history-entry" key={`${entry.usedAt}-${index}`} onClick={() => { void request<AudioFileRecord>("detail", { file_id: entry.fileId }).then(onSelect).catch((reason) => setError(String(reason))); }}><strong>{entry.fileName}</strong><small>{({ play: "播放", copy: "复制", export: "导出", drag: "拖放" } as Record<string, string>)[entry.action]} · {new Date(entry.usedAt).toLocaleString()}</small></button>)}</details>
      </section>
      <aside className="organization-inspector" aria-label="个人记录编辑">
        <h2>{draftId ? "编辑" : "创建"}{draftKind === "folder" ? "文件夹" : "播放列表"}</h2>
        {draft && draft.revision !== draftRevision ? <p className="organization-hint">集合记录已变化。请重新选择左侧集合载入最新内容；旧编辑不会覆盖新记录。</p> : null}
        <label>集合名称<input aria-label="集合名称" value={draftName} maxLength={120} onChange={(event) => setDraftName(event.target.value)} /></label>
        <label>集合描述<textarea aria-label="集合描述" maxLength={2000} value={draftDescription} onChange={(event) => setDraftDescription(event.target.value)} /></label>
        <label>上级文件夹<select aria-label="上级文件夹" value={draftParent} onChange={(event) => setDraftParent(event.target.value)}><option value="">最外层</option>{tree.filter(({ item }) => item.kind === "folder" && item.id !== draftId).map(({ item, depth }) => <option key={item.id} value={item.id}>{"　".repeat(depth)}{item.name}</option>)}</select></label>
        <div className="organization-actions"><button className="quiet-button" disabled={busy || !draftName.trim()} onClick={() => { void saveCollection(); }}>{draftId ? "保存修改" : "创建"}</button>{draftId ? <button className="quiet-button" disabled={busy} onClick={() => setDeleteArmed(true)}>删除集合</button> : null}</div>
        {deleteArmed && draft ? <div className="organization-confirm" role="group" aria-label="确认删除集合"><p>只删除“{draft.name}”的个人引用，不删除音频。非空文件夹需先整理内容。</p><button className="quiet-button" disabled={busy} onClick={() => { void mutate("delete_collection", { collection_id: draft.id, expected_revision: draft.revision }).then((result) => { if (result) { setCollectionId(""); newCollection("playlist"); } }); }}>确认删除引用</button><button className="quiet-button" onClick={() => setDeleteArmed(false)}>保留</button></div> : null}
        {current ? <div className="organization-actions"><button className="quiet-button" disabled={busy} onClick={() => { const siblings = data.collections.filter((item) => (item.parent_id || null) === (current.parent_id || null)).sort((first, second) => first.position - second.position); const index = siblings.findIndex((item) => item.id === current.id); if (index > 0) void reorderCollection(current.id, siblings[index - 1]); }}>同级上移</button><button className="quiet-button" disabled={busy} onClick={() => { const siblings = data.collections.filter((item) => (item.parent_id || null) === (current.parent_id || null)).sort((first, second) => first.position - second.position); const index = siblings.findIndex((item) => item.id === current.id); if (index < siblings.length - 1) void reorderCollection(siblings[index + 1].id, current); }}>同级下移</button></div> : null}
        {selected ? <><h2 className="organization-selected-name">{selected.fileName}</h2><MetadataEditor api={api} fileId={selected.id} fileIds={checked.size ? [...checked] : [selected.id]} refreshVersion={refreshVersion} onChanged={onChanged} /></> : null}
      </aside>
    </div>
    </fieldset>
  </main>;
}

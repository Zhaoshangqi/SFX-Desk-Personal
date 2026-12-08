import { createRoot } from "react-dom/client";
import App from "../src/App";
import type { AudioFileRecord, RetrievalDiagnostics, SavedSearchNode, SearchResponse } from "../src/contracts";
import type { DesktopApi } from "../src/lib/backend";
import { emptyOrganization, type SearchOptions } from "../src/organization-model";

const categories = [
  ["METLImpt", "Metal", "金属", "撞击"], ["DOORSlm", "Doors", "门", "关门"],
  ["MECHMech", "Machines", "机械", "运动"], ["WOODImpt", "Wood", "木材", "撞击"],
  ["UIMvmt", "UI", "用户界面", "动作"], ["GLASImpt", "Glass", "玻璃", "撞击"],
  ["ELECSprk", "Electricity", "电流", "火花"], ["SWSHWhsh", "Whooshes", "嗖嗖声", "掠过"],
] as const;
const clips = [
  "METLImpt_Heavy Steel Plate - Dry 01.wav", "METLImpt_Iron Panel Slam - Close 04.wav",
  "METLImpt_Aluminum Housing Tap 07.wav", "METLImpt_Hollow Pipe Clang - Ring 03.wav",
  "METLImpt_Steel Impact - Short Tail 02.wav", "METLImpt_Brushed Metal Drop 05.wav",
  "DOORSlm_Industrial Hatch - Heavy Close.wav", "DOORSlm_Metal Locker Slam 09.wav",
  "DOORSlm_Metal Service Door - Latch.wav", "MECHMech_Steel Lever Snap 04.wav",
  "MECHMech_Metal Clamp Release 03.wav", "MECHMech_Ratchet and Metal Clank.wav",
  "WOODImpt_Wood Block Tap with Metal Plate.wav", "WOODImpt_Metal Frame on Wood.wav",
  "UIMvmt_Metal Toggle Confirm.wav", "UIMvmt_Short Steel Tab Open.wav",
  "GLASImpt_Glass in Metal Frame.wav", "ELECSprk_Steel Contact Spark.wav",
  "SWSHWhsh_Metal Blade Short Pass.wav", "SWSHWhsh_Metal Rod Air Cut 03.wav",
];
const libs = [
  { id: "field", name: "Field Recordings", rootPath: "/fixture/Field Recordings", fileCount: 844, failedCount: 0, status: "ready" },
  { id: "studio", name: "Studio Foley", rootPath: "/fixture/Studio Foley", fileCount: 1268, failedCount: 0, status: "ready" },
  { id: "design", name: "Designed Effects", rootPath: "/fixture/Designed Effects", fileCount: 1536, failedCount: 0, status: "ready" },
];
const previewPackages = ["Field Recordings", "Studio Foley", "No Artwork"];
const auditWindow = window as Window & {
  workbenchAuditionProof?: { source: string; region: string; soundRanges: [number, number][] };
  workbenchHoldSearch?: (query: string) => Promise<void> | undefined;
  workbenchHoldClip?: () => Promise<void> | undefined;
};
const auditionProof = auditWindow.workbenchAuditionProof;
const rows: AudioFileRecord[] = clips.map((fileName, i) => {
  const library = i < previewPackages.length ? libs[0] : libs[i % libs.length];
  const folder = `${library.rootPath}/${previewPackages[i] ?? (i === 6 ? previewPackages[0] : "Metal Impacts")}`;
  return {
  id: i + 1,
  libraryId: library.id,
  path: `${folder}/${fileName}`,
  parentPath: folder,
  fileName, extension: "wav", sizeBytes: (2 + i) * 48332,
    durationMs: auditionProof && i === 0 ? 1500 : [1830, 1240, 860, 2580, 1210, 3020, 1760, 880, 1140, 620][i % 10],
    sampleRate: i % 3 || (auditionProof && i === 0) ? 48000 : 96000, channels: i % 3 ? 1 : 2,
  ucsCatid: fileName.split("_")[0], ucsCategory: categories.find(([key]) => key === fileName.split("_")[0])?.[1],
  score: .72 - i * .012, semanticScore: .72 - i * .012, ucsConfidence: .96 - i * .012,
  description: i === 0 ? "厚钢板的近距离撞击。起音清晰，尾巴短；可作为金属UI和机械撞击的起音层。" : "合成音效预览，供工作台布局对比。",
  favorite: i === 2,
  };
});
const scopes = new Map<string, SearchResponse>();
const previewOptions = new URLSearchParams(location.search);
const pagingDemo = previewOptions.has("paging");
const waveformDemo = previewOptions.has("waveform");
const saved = new Map<string, { node: SavedSearchNode; snapshot: SearchResponse }>();
const executed = new Map<string, SearchOptions>();
let injectExpiry = previewOptions.has("expire");
const longBrowse = pagingDemo ? [...rows, ...Array.from({ length: 2450 - rows.length }, (_, index) => {
  const row = rows[index % rows.length];
  const id = rows.length + index + 1;
  const fileName = `Metal Impacts - ${String(id).padStart(4, "0")}.wav`;
  return { ...row, id, fileName, path: `${row.parentPath}/${fileName}` };
})] : rows;
let serial = 0;
const trace: { method: string; params: Record<string, unknown> }[] = [];
Object.assign(window, { workbenchPreviewTrace: trace });

function signal(i: number, count: number, variant: number) {
  const p = i / count;
  return (Math.exp(-p * (5 + variant % 8)) * Math.min(1, p * 100) +
    .17 * Math.exp(-Math.abs(p - .37) * 24) + .07 * Math.exp(-Math.abs(p - .66) * 36)) *
    (Math.sin(i * .57 * (1 + variant % 3)) * .59 + Math.sin(i * .119 + variant) * .32);
}

function peaks(id: number, bins: number) {
  return Array.from({ length: bins }, (_, i) => Math.max(.013,
    ...Array.from({ length: 11 }, (_, j) => Math.abs(signal(i * 11 + j, bins * 11, id)))));
}

const audioUrls = new Map<string, string>();
function audioUrl(file: AudioFileRecord, start = 0, end = file.durationMs! / 1000, reverse = false) {
  const rate = 22050;
  const first = Math.round(rate * start);
  const last = Math.round(rate * end);
  const count = last - first;
  const key = [file.id, first, last, reverse].join(":");
  if (audioUrls.has(key)) return audioUrls.get(key)!;
  const data = new DataView(new ArrayBuffer(44 + 2 * count));
  for (const [offset, word] of [[0, "RIFF"], [8, "WAVE"], [12, "fmt "], [36, "data"]] as const) {
    for (let i = 0; i < word.length; i++) data.setUint8(offset + i, word.charCodeAt(i));
  }
  data.setUint32(4, 36 + count * 2, true);
  data.setUint32(16, 16, true);
  data.setUint16(20, 1, true); data.setUint16(22, 1, true);
  data.setUint32(24, rate, true); data.setUint32(28, rate * 2, true);
  data.setUint16(32, 2, true); data.setUint16(34, 16, true);
  data.setUint32(40, count * 2, true);
  for (let i = 0; i < count; i++) data.setInt16(44 + i * 2, signal(reverse ? last - 1 - i : first + i, Math.round(rate * file.durationMs! / 1000), file.id) * 9000, true);
  const url = URL.createObjectURL(new Blob([data.buffer], { type: "audio/wav" }));
  audioUrls.set(key, url);
  return url;
}

function request(method: string, params: Record<string, unknown> = {}): unknown {
  trace.push({ method, params });
  const file = longBrowse[Number(params.file_id) - 1] ?? rows[0];
  const offset = Number(params.offset ?? 0);
  const limit = Number(params.limit ?? 200);
  const page = (response: SearchResponse) => ({ ...response, results: response.results.slice(offset, offset + limit), hasMore: offset + limit < response.total });
  switch (method) {
    case "package_cover": return previewCover(Number(params.file_id) - 1);
    case "package_covers": {
      const byFile: Record<string, string | null> = {};
      const covers: Record<string, unknown> = {};
      for (const id of params.file_ids as number[]) {
        const row = longBrowse[id - 1];
        const index = row?.libraryId === "field" ? previewPackages.indexOf(row.parentPath.split("/").at(-1) ?? "") : -1;
        const cover = previewCover(index, params.thumbnail === true);
        const packageId = `fixture-pack-${index}`;
        byFile[id] = cover ? packageId : null;
        if (cover) covers[packageId] ??= { packageId, libraryId: row.libraryId, pathPrefix: row.parentPath, ...cover };
      }
      return { byFile, covers };
    }
    case "list_workspaces": return { workspaces: [], activeId: null };
    case "list_search_nodes": return pagingDemo ? { version: 1, nodes: [...saved.values()].map(({ node }) => node), activeId: null, limits: { maxNodes: 32, maxRows: 2000000, maxBytes: 134217728 } } : null;
    case "save_search_node": {
      const token = String(params.session_id);
      const options = executed.get(token);
      const snapshot = scopes.get(token);
      if (!options || !snapshot || !pagingDemo) return null;
      const id = String(params.node_id);
      const node = { id, options, parentId: params.parent_id ? String(params.parent_id) : null, title: options.query, collapsed: false, offset: 0, total: snapshot.total, selectedId: null, scrollTop: 0, createdAt: "2026-12-04", updatedAt: "2026-12-04" };
      saved.set(id, { node, snapshot });
      return node;
    }
    case "update_search_node": {
      const node = saved.get(String(params.node_id))?.node;
      if (!node) return null;
      if (params.offset !== undefined) node.offset = Number(params.offset);
      if (params.scroll_top !== undefined) node.scrollTop = Number(params.scroll_top);
      if (params.selected_id !== undefined) node.selectedId = params.selected_id === null ? null : Number(params.selected_id);
      return { ...node };
    }
    case "jobs": return [];
    case "health": return { files: 3648, vectors: 3648, freeBytes: 84000000000, searchWarmup: { state: "ready" } };
    case "organization": return { ...emptyOrganization, tags: [{ tag: "近景", count: 4 }], collections: [{ id: "marks", name: "项目选材", kind: "playlist", count: 3 }] };
    case "facets": return { categories: categories.map(([catid, category, categoryZh, subcategoryZh]) =>
      ({ catid, category, categoryZh, subcategory: category, subcategoryZh, count: rows.filter((row) => row.ucsCatid === catid).length })), history: [] };
    case "waveform_thumbnail": return { fileId: file.id, sourceIdentity: file.id.toString(16).padStart(64, "0"),
      peaks: peaks(file.id, 52), duration: file.durationMs! / 1000, channels: file.channels, sampleRate: file.sampleRate };
    case "detail": return file;
    case "preview": {
      if (waveformDemo && file.id === 5) throw new Error("示例：无法读取该音效的波形");
      if (params.phase === "region") {
        const start = Number(params.start), end = Number(params.end), duration = end - start;
        const proof = file.id === 1 && start === .1 && end === 1.4 && params.reverse === true &&
          params.pitch_semitones === 7 && params.channel === "right" ? auditionProof : undefined;
        return { previewPath: proof?.region ?? audioUrl(file, start, end, params.reverse === true), fileId: file.id, duration, sourceIdentity: `fixture-${file.id}`,
          ...(params.reverse ? { reversed: true } : {}), ...(params.active_threshold_dbfs !== undefined ? { activeRanges: proof?.soundRanges ?? [[duration * .04, duration * .4], [duration * .55, duration * .87]] } : {}) };
      }
      const waveform = peaks(file.id, 260);
      const channels = waveformDemo && file.id === 4 ? 6 : file.channels ?? 1;
      return { fileId: file.id, path: waveformDemo && params.phase === "waveform" ? "" : (file.id === 1 ? auditionProof?.source : undefined) ?? audioUrl(file), duration: file.durationMs! / 1000, sourceIdentity: `fixture-${file.id}`,
        peaks: waveform, channels, sampleRate: file.sampleRate,
        channelPeaks: Array.from({ length: channels }, (_, index) => index === 0 ? waveform : peaks(file.id + 3 * index, 260)) };
    }
    case "prepare_clip": {
      const { start, end } = params;
      const reverse = params.reverse === true;
      return { token: reverse ? "fixture-reverse-clip" : "fixture-forward-clip", duration: Number(end) - Number(start),
        previewPath: audioUrl(file, Number(start), Number(end), reverse), ...(reverse ? { reversed: true } : {}),
        ...(params.channel ? { channel: params.channel, channels: 1 } : { channels: file.channels }), ...(params.pitch_semitones ? { pitchSemitones: params.pitch_semitones } : {}) };
    }
    case "start_scan": return { jobId: "preview-only", libraryId: "field" };
    case "search_result_facets": {
      const result = params.tree_node_id ? saved.get(String(params.tree_node_id))?.snapshot : scopes.get(String(params.session_id));
      if (!result) return null;
      return { total: result.total, categories: categories.map(([key, category, categoryZh]) => ({
        category, categoryZh, count: result.results.filter((item) => item.ucsCatid === key).length,
      })).filter((item) => item.count > 0), uncategorized: 0 };
    }
    case "search": {
      if (params.tree_node_id) {
        const entry = saved.get(String(params.tree_node_id));
        if (!entry) return null;
        const response = { ...entry.snapshot, sessionId: `fixture-${++serial}` };
        scopes.set(response.sessionId, response);
        executed.set(response.sessionId, entry.node.options);
        return page(response);
      }
      if (params.session_id) {
        const token = String(params.session_id);
        if (pagingDemo && injectExpiry && offset > 0) {
          injectExpiry = false;
          scopes.delete(token);
          throw Object.assign(new Error("搜索结果快照已过期"), { code: "search_snapshot_unavailable" });
        }
        const response = scopes.get(token);
        return response ? page(response) : null;
      }
      const withinResults = Boolean(params.within_session);
      if (withinResults && new URLSearchParams(location.search).has("stale")) throw new Error("搜索结果快照已过期或服务已重启，请取消结果内搜索后重新搜索；未扩大搜索范围");
      const all = withinResults ? scopes.get(String(params.within_session))?.results ?? [] : pagingDemo && params.query ? longBrowse : rows;
      const filters = (params.filters ?? {}) as Record<string, unknown>;
      const query = String(params.query ?? "").trim();
      const results = all.filter((row) =>
        row.id !== params.reference_id &&
        (!filters.libraryId || row.libraryId === filters.libraryId) &&
        (!filters.pathPrefix || row.parentPath === filters.pathPrefix || row.parentPath.startsWith(`${filters.pathPrefix}/`)) &&
        (!filters.ucs || row.ucsCatid === filters.ucs) &&
        (!filters.ucsCategory || categories.find(([key]) => key === row.ucsCatid)?.[1] === filters.ucsCategory) &&
        (!filters.extension || row.extension === filters.extension) &&
        (!filters.channels || row.channels === filters.channels) &&
        (!filters.favorite || row.favorite) &&
        (!filters.minDuration || row.durationMs! >= Number(filters.minDuration) * 1000) &&
        (!filters.maxDuration || row.durationMs! <= Number(filters.maxDuration) * 1000) &&
        (!withinResults || !query || (query === "短尾" ? row.durationMs! < 1500 : row.fileName.toLowerCase().includes(query.toLowerCase())))
      );
      if (params.sort === "similarity-desc" || params.sort === "similarity-asc") {
        const sign = params.sort === "similarity-asc" ? 1 : -1;
        results.sort((a, b) => sign * ((a.semanticScore ?? 0) - (b.semanticScore ?? 0)) || a.id - b.id);
      }
      const policy = params.retrieval_policy as SearchOptions["retrievalPolicy"];
      const focused = pagingDemo && query && policy?.mode === "focused" && results.length > 2000;
      const returned = focused ? results.slice(0, 2000) : results;
      const retrieval: RetrievalDiagnostics | undefined = focused ? { version: 1, algorithm: "clap-tail-v1", scoreDomain: "clap_similarity", requestedMode: "focused",
        applied: true, reason: "auto_distribution", threshold: .22, candidateCount: results.length, semanticCandidateCount: results.length,
        semanticAcceptedCount: results.length, keywordCandidateCount: 0, acceptedCount: returned.length, excludedCount: results.length - returned.length,
        keywordRetainedBelowThreshold: 0, matchedBeforeLimit: results.length, resultLimit: 2000 } : undefined;
      const response = { sessionId: `fixture-${++serial}`, results: returned, total: returned.length, totalIsExact: true, hasMore: false,
        elapsedMs: 248, withinResults, ...(withinResults ? { scopeTotal: all.length } : {}),
        ...(retrieval ? { retrieval } : {}),
        ...(query ? { translatedQuery: query === "短尾" ? "Short tail" : "Short, dry metal impact" } : {}) } satisfies SearchResponse;
      scopes.set(response.sessionId, response);
      executed.set(response.sessionId, { query, filters: filters as SearchOptions["filters"], mode: String(params.mode ?? "hybrid"), sort: String(params.sort ?? "relevance"), retrievalPolicy: policy });
      return page(response);
    }
    default: return null;
  }
}

const api = {
  request: async (method: string, params?: Record<string, unknown>) => {
    if (waveformDemo && method === "preview") await new Promise((resolve) => setTimeout(resolve, params?.phase === "waveform" ? 320 : 420));
    const result = request(method, params);
    if (method === "prepare_clip") {
      const held = auditWindow.workbenchHoldClip?.();
      if (held) await held;
    }
    return result;
  },
  scheduledRequest: (method: string, params: Record<string, unknown>, scope: string, owner?: string) => {
    let cancelled = false;
    const operation = Promise.resolve().then(async () => {
      if (cancelled) throw Object.assign(new Error("Fixture request cancelled"), { code: "request_cancelled" });
      const response = request(method, params);
      if (method === "search") {
        const held = auditWindow.workbenchHoldSearch?.(String(params.query ?? ""));
        if (held) await held;
      }
      return response;
    });
    return Object.assign(operation, { cancel: async () => {
      cancelled = true;
      if (method === "search") trace.push({ method: "fixture_cancel_search", params: { scope, owner, query: params.query } });
      return { scope, owner, generation: 1, status: "requested" };
    } });
  },
  listLibraries: async () => libs,
  inspectSoundSeekerIndex: async () => ({ detected: false, libraries: [] }),
  toAssetUrl: (path: string) => path,
  chooseLibrary: async () => null,
  transferFiles: () => Promise.resolve({ status: "cancelled", effect: 0 }),
  transferClip: (token: string, clipboard: boolean) => {
    trace.push({ method: "transfer_clip", params: { token, clipboard } });
    return Promise.resolve({ status: "cancelled", effect: 0 });
  },
} as unknown as DesktopApi;

const coverCache = new Map<string, { packageName: string; src: string }>();
function previewCover(index: number, thumbnail = false) {
  if (index !== 0 && index !== 1) return null;
  const key = `${index}:${thumbnail}`;
  const saved = coverCache.get(key);
  if (saved) return saved;
  const canvas = document.createElement("canvas");
  canvas.width = thumbnail ? 96 : 384;
  canvas.height = thumbnail ? 48 : 192;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  if (thumbnail) ctx.scale(.25, .25);
  const [ink, paper] = index === 0 ? ["#f3d5a5", "#2b303b"] : ["#bbeddf", "#263d3b"];
  ctx.fillStyle = paper;
  ctx.fillRect(0, 0, 384, 192);
  ctx.fillStyle = ink;
  for (let x = 12; x < 374; x += 3) {
    const energy = .16 + .84 * Math.exp(-((x - 115 - index * 122) ** 2) / 2700);
    const height = 110 * energy * (.16 + .84 * Math.abs(Math.sin(x * .143) * Math.cos(x * .061)));
    ctx.globalAlpha = x % 2 === 0 ? .68 : .32;
    ctx.fillRect(x, 60 - height / 2, 1, height);
  }
  ctx.globalAlpha = 1;
  ctx.fillRect(18, 114, 348, 1);
  ctx.font = "bold 27px Segoe UI, sans-serif";
  ctx.fillText(previewPackages[index], 18, 151);
  ctx.font = "12px monospace";
  ctx.fillText(`SYNTHETIC PREVIEW / 0${index + 1}`, 20, 174);
  const cover = { packageName: previewPackages[index], src: canvas.toDataURL("image/webp", .78) };
  coverCache.set(key, cover);
  return cover;
}

createRoot(document.getElementById("root")!).render(<App api={api} />);

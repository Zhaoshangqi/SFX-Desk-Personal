import { Channel, convertFileSrc, invoke } from "@tauri-apps/api/core";
import { open, type OpenDialogOptions } from "@tauri-apps/plugin-dialog";
import { NativeTransfers } from "./native-transfer";
import type { DiagnosticExport, NativeDiagnostics } from "../native-diagnostics";
import type { StartupCatalogPreview } from "../startup-preview";
import type { UpdateCheck, UpdateClient, UpdateProgress } from "../UpdateSettings";
import { requestError, scheduleRequest, type RequestScope, type ScheduledRequest } from "./request-scheduling";
import type {
  AudioFileRecord,
  LibraryRecord,
  ScanSummary,
  SoundSeekerIndexStatus,
} from "../contracts";

export interface NativeTransferResult {
  status: "dropped" | "cancelled" | "copied" | "not_started";
  effect: number;
}

export type NativeTransferOperation = Promise<NativeTransferResult | void> & { cancelBeforeStart?: () => void };

export interface DesktopApi {
  updates?: UpdateClient;
  openQuickSearch?(): Promise<void>;
  diagnostics?(): Promise<NativeDiagnostics>;
  chooseDiagnosticDirectory?(): Promise<string | null>;
  exportDiagnostics?(directory: string): Promise<DiagnosticExport>;
  productInfo?(): Promise<{ supports_soundseeker_import: boolean }>;
  chooseLibrary(): Promise<string | null>;
  inspectSoundSeekerIndex(): Promise<SoundSeekerIndexStatus>;
  listLibraries(): Promise<LibraryRecord[]>;
  scanLibrary(root: string): Promise<ScanSummary>;
  searchAudio(query: string, limit: number): Promise<AudioFileRecord[]>;
  startupCatalog?(): Promise<StartupCatalogPreview | null>;
  toAssetUrl(path: string): string;
  request?<Result>(method: string, params?: Record<string, unknown>): Promise<Result>;
  scheduledRequest?<Result>(method: string, params: Record<string, unknown>, scope: RequestScope, owner?: string): ScheduledRequest<Result>;
  chooseExport?(): Promise<string | null>;
  chooseBackup?(): Promise<string | null>;
  chooseReference?(): Promise<string | null>;
  revealFile?(fileId: number): Promise<void>;
  transferFiles?(fileIds: number[], clipboard: boolean): NativeTransferOperation;
  transferClip?(token: string, clipboard: boolean): NativeTransferOperation;
}

let nativeTransfers: NativeTransfers | undefined;
const transfers = () => nativeTransfers ??= new NativeTransfers(invoke, window);
const transferOperation = (method: "transfer_files" | "transfer_clip", params: Record<string, unknown>): NativeTransferOperation => {
  const operation = transfers().transfer(method, params);
  return Object.assign(operation.catch((error: unknown) => {
    throw new Error(typeof error === "object" && error && "message" in error ? String(error.message) : String(error));
  }), { cancelBeforeStart: operation.cancelBeforeStart });
};

async function chooseSinglePath(options: Omit<OpenDialogOptions, "multiple">): Promise<string | null> {
  const selected = await open({ ...options, multiple: false });
  return typeof selected === "string" ? selected : null;
}

export const desktopApi: DesktopApi = {
  updates: {
    version: () => invoke<string>("desktop_update_version"),
    check: () => invoke<UpdateCheck>("check_desktop_update"),
    download(onProgress) {
      const progress = new Channel<UpdateProgress>();
      progress.onmessage = onProgress;
      return invoke<void>("download_desktop_update", { progress });
    },
    restart: () => invoke<void>("install_desktop_update"),
  },
  openQuickSearch() {
    return invoke<void>("open_quick_search").catch((error: unknown) => { throw requestError(error); });
  },
  diagnostics() {
    return invoke<NativeDiagnostics>("worker_diagnostics").catch((error: unknown) => { throw requestError(error); });
  },
  chooseDiagnosticDirectory() {
    return chooseSinglePath({ directory: true, title: "选择诊断导出目录（非 C 盘）" });
  },
  exportDiagnostics(directory) {
    return invoke<DiagnosticExport>("export_diagnostics", { directory }).catch((error: unknown) => { throw requestError(error); });
  },
  productInfo() {
    return invoke<{ supports_soundseeker_import: boolean }>("get_product_info");
  },
  startupCatalog() {
    return invoke<StartupCatalogPreview | null>("read_startup_catalog");
  },
  request<Result>(method: string, params: Record<string, unknown> = {}) {
    return (method === "list_workspaces" ? invoke<Result>("list_library_workspaces") : invoke<Result>("worker_request", { method, params })).catch((error: unknown) => {
      throw requestError(error);
    });
  },
  scheduledRequest<Result>(method: string, params: Record<string, unknown>, scope: RequestScope, owner?: string) {
    return scheduleRequest<Result>(invoke, method, params, scope, owner);
  },
  chooseExport() {
    return chooseSinglePath({ directory: true, title: "选择导出目录" });
  },
  chooseBackup() {
    return chooseSinglePath({ title: "选择个人记录备份", filters: [{ name: "SFX Desk 个人备份", extensions: ["sfxbackup"] }] });
  },
  chooseReference() {
    return chooseSinglePath({ title: "选择用于相似检索的外部音频", filters: [{ name: "参考音频（最多30MiB）", extensions: ["wav", "mp3", "flac", "aif", "aiff", "ogg"] }] });
  },
  revealFile(fileId) {
    return invoke<void>("reveal_file", { fileId }).catch((error: unknown) => { throw requestError(error); });
  },
  transferFiles(fileIds, clipboard) {
    return transferOperation("transfer_files", { fileIds, clipboard });
  },
  transferClip(token, clipboard) {
    return transferOperation("transfer_clip", { token, clipboard });
  },
  chooseLibrary() {
    return chooseSinglePath({ directory: true, title: "选择本地音效素材库" });
  },
  inspectSoundSeekerIndex() {
    return invoke<SoundSeekerIndexStatus>("inspect_soundseeker_index");
  },
  listLibraries() {
    return invoke<LibraryRecord[]>("list_libraries");
  },
  scanLibrary(root) {
    return invoke<ScanSummary>("scan_library", { root });
  },
  searchAudio(query, limit) {
    return invoke<AudioFileRecord[]>("search_audio", { query, limit });
  },
  toAssetUrl(path) {
    return convertFileSrc(path);
  },
};

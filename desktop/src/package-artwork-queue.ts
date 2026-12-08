import type { AudioFileRecord } from "./contracts";
import type { DesktopApi } from "./lib/backend";
import type { OwnedRequest } from "./lib/request-scheduling";
import { sourceBreadcrumb } from "./source-breadcrumb";

export interface PackageArtwork {
  packageId: string;
  packageName: string;
  libraryId: string;
  pathPrefix: string;
  src: string;
}

interface ArtworkBatch {
  byFile: Record<string, string | null>;
  covers: Record<string, PackageArtwork>;
}

type Listener = (value: PackageArtwork | null) => void;
interface Entry { file: AudioFileRecord; loaded: boolean; listeners: Set<Listener> }
interface Batch { entries: [string, Entry][]; operation?: OwnedRequest<ArtworkBatch> }
export const artworkKey = (file: AudioFileRecord) => JSON.stringify([file.id, file.libraryId, file.path, file.parentPath]);

export function resolvePackageArtwork(response: ArtworkBatch | null, file: AudioFileRecord): PackageArtwork | null {
  const id = response?.byFile?.[String(file.id)];
  if (typeof id !== "string" || !Object.hasOwn(response!.covers ?? {}, id)) return null;
  const cover = response!.covers[id];
  if (!cover || cover.packageId !== id || cover.libraryId !== file.libraryId || typeof cover.packageName !== "string"
      || typeof cover.pathPrefix !== "string" || typeof cover.src !== "string" || !/^data:image\/(?:jpeg|png|webp);base64,/.test(cover.src)) return null;
  return sourceBreadcrumb(file, { id: cover.libraryId, rootPath: cover.pathPrefix, name: cover.packageName }).length ? cover : null;
}

export function requestPackageArtwork(api: DesktopApi, fileIds: number[], thumbnail: boolean, owner: string): OwnedRequest<ArtworkBatch> {
  const params = { file_ids: fileIds, thumbnail };
  return api.scheduledRequest ? api.scheduledRequest<ArtworkBatch>("package_covers", params, "thumbnail", owner)
    : api.request ? api.request<ArtworkBatch>("package_covers", params) : Promise.reject(new Error("Package artwork unavailable"));
}

export function cancelArtworkRequest(operation?: OwnedRequest<unknown>) {
  try { void operation?.cancel?.().catch(() => {}); } catch {}
}

export function createPackageArtworkQueue(api: DesktopApi, { delay = 70, capacity = 256, ttl = 60000 } = {}) {
  const owner = `pack-${crypto.randomUUID()}`;
  const entries = new Map<string, Entry>();
  const cached = new Map<string, { packageId: string | null; expires: number }>();
  const packages = new Map<string, PackageArtwork>();
  const listeners = new Set<() => void>();
  let version = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let running: Batch | undefined;
  const fromCache = (key: string) => {
    const binding = cached.get(key);
    if (!binding || binding.expires <= Date.now()) return undefined;
    return binding.packageId === null ? null : packages.get(binding.packageId);
  };
  const remember = (key: string, cover: PackageArtwork | null) => {
    if (cover) {
      packages.delete(cover.packageId);
      packages.set(cover.packageId, cover);
      if (packages.size > capacity) packages.delete(packages.keys().next().value!);
    }
    cached.delete(key);
    cached.set(key, { packageId: cover?.packageId ?? null, expires: Date.now() + (cover ? ttl : Math.min(ttl, 4000)) });
    if (cached.size > capacity * 8) cached.delete(cached.keys().next().value!);
  };
  const schedule = () => {
    if (running || timer !== undefined || ![...entries.values()].some((entry) => !entry.loaded)) return;
    timer = setTimeout(() => {
      timer = undefined;
      const pending = [...entries].filter(([, entry]) => !entry.loaded).slice(0, 24);
      if (!pending.length) return;
      const batch: Batch = { entries: pending };
      running = batch;
      try { batch.operation = requestPackageArtwork(api, [...new Set(pending.map(([, entry]) => entry.file.id))], true, owner); }
      catch (reason) { batch.operation = Promise.reject(reason); }
      void Promise.resolve(batch.operation).catch(() => null).then((response) => {
        if (running !== batch) return;
        let changed = false;
        for (const [key, entry] of pending) {
          if (entries.get(key) !== entry) continue;
          const cover = resolvePackageArtwork(response, entry.file);
          const shared = cover && packages.get(cover.packageId);
          const value = shared?.src === cover?.src && shared?.pathPrefix === cover?.pathPrefix && shared?.libraryId === cover?.libraryId ? shared ?? null : cover;
          entry.loaded = true;
          remember(key, value);
          entry.listeners.forEach((listener) => listener(value));
          changed ||= Boolean(value);
        }
        if (changed) { version++; listeners.forEach((listener) => listener()); }
      }).finally(() => {
        if (running === batch) { running = undefined; schedule(); }
      });
    }, delay);
  };
  return {
    get(file: AudioFileRecord) { return fromCache(artworkKey(file)) ?? null; },
    version: () => version,
    changed(listener: () => void) { listeners.add(listener); return () => { listeners.delete(listener); }; },
    subscribe(file: AudioFileRecord, listener: Listener) {
      const key = artworkKey(file);
      const saved = fromCache(key);
      let entry = entries.get(key);
      if (!entry) { entry = { file, loaded: saved !== undefined, listeners: new Set() }; entries.set(key, entry); }
      entry.listeners.add(listener);
      listener(saved ?? null);
      schedule();
      return () => {
        entry.listeners.delete(listener);
        if (entry.listeners.size || entries.get(key) !== entry) return;
        entries.delete(key);
        if (running && !running.entries.some(([id, member]) => entries.get(id) === member)) {
          const { operation } = running;
          running = undefined;
          cancelArtworkRequest(operation);
          schedule();
        }
        if (!entries.size && timer !== undefined) { clearTimeout(timer); timer = undefined; }
      };
    },
  };
}

const queues = new WeakMap<DesktopApi, ReturnType<typeof createPackageArtworkQueue>>();
export function packageArtworkQueue(api: DesktopApi) {
  let queue = queues.get(api);
  if (!queue) { queue = createPackageArtworkQueue(api); queues.set(api, queue); }
  return queue;
}

import type { AudioFileRecord } from "./contracts";
import type { DesktopApi } from "./lib/backend";
import type { OwnedRequest } from "./lib/request-scheduling";

export interface ThumbnailResult {
  fileId: number;
  sourceIdentity: string;
  peaks: number[];
  duration: number;
  channels: number;
  sampleRate: number;
}
export type ThumbnailState = { status: "pending" | "loading" } | { status: "ready"; value: ThumbnailResult } | { status: "error"; error: string };
type Listener = (state: ThumbnailState) => void;
interface Entry { file: AudioFileRecord; state: ThumbnailState; expires: number; listeners: Set<Listener>; operation?: OwnedRequest<ThumbnailResult> }
export const thumbnailKey = (file: AudioFileRecord) => JSON.stringify([file.id, file.path, file.sizeBytes]);

function validResult(value: ThumbnailResult, id: number) {
  return value && value.fileId === id && typeof value.sourceIdentity === "string" && /^[a-f0-9]{64}$/.test(value.sourceIdentity)
    && Number.isFinite(value.duration) && value.duration > 0 && Number.isInteger(value.channels) && value.channels > 0
    && Number.isInteger(value.sampleRate) && value.sampleRate > 0 && Array.isArray(value.peaks)
    && value.peaks.length > 0 && value.peaks.length <= 96 && value.peaks.every((peak) => Number.isFinite(peak) && peak >= 0);
}

export function createThumbnailQueue(api: DesktopApi, { delay = 80, ttl = 30000, capacity = 512 } = {}) {
  const owner = `thumb-${crypto.randomUUID()}`;
  const entries = new Map<string, Entry>();
  const cache = new Map<string, { state: ThumbnailState; expires: number }>();
  let timer: ReturnType<typeof setTimeout> | undefined;
  let running = false;
  let foregroundRequests = 0;
  const expiry = (state: ThumbnailState) => Date.now() + (state.status === "error" ? Math.min(ttl, 5000) : ttl);
  const publish = (entry: Entry, state: ThumbnailState) => { entry.state = state; entry.expires = expiry(state); entry.listeners.forEach((listener) => listener(state)); };
  const remember = (key: string, state: ThumbnailState) => {
    cache.delete(key);
    cache.set(key, { state, expires: expiry(state) });
    while (cache.size > capacity) cache.delete(cache.keys().next().value!);
  };
  const schedule = (wait = delay) => {
    if (foregroundRequests || running || timer !== undefined || ![...entries.values()].some((entry) => entry.state.status === "pending")) return;
    timer = setTimeout(() => {
      timer = undefined;
      const next = [...entries.entries()].find(([, entry]) => entry.state.status === "pending");
      if (!next) return;
      const [key, entry] = next;
      running = true;
      publish(entry, { status: "loading" });
      const owns = () => entries.get(key) === entry;
      if (!owns()) { running = false; schedule(); return; }
      let request: OwnedRequest<ThumbnailResult>;
      try {
        request = api.scheduledRequest ? api.scheduledRequest<ThumbnailResult>("waveform_thumbnail", { file_id: entry.file.id }, "thumbnail", owner)
          : api.request ? api.request<ThumbnailResult>("waveform_thumbnail", { file_id: entry.file.id })
          : Promise.reject(new Error("当前接口不支持列表波形"));
      } catch (error) { request = Promise.reject(error); }
      entry.operation = request;
      const ownsOperation = () => owns() && entry.operation === request;
      void Promise.resolve(request).then((value) => {
        if (!ownsOperation()) return;
        if (!validResult(value, entry.file.id)) throw new Error("波形数据无效或不属于当前文件");
        const state: ThumbnailState = { status: "ready", value };
        remember(key, state); publish(entry, state);
      }).catch((error: unknown) => {
        if (!ownsOperation()) return;
        const state: ThumbnailState = { status: "error", error: (error instanceof Error ? error.message : String(error)).slice(0, 240) };
        remember(key, state); publish(entry, state);
      }).finally(() => { running = false; schedule(0); });
    }, wait);
  };
  return {
    pause() {
      foregroundRequests++;
      if (timer !== undefined) { clearTimeout(timer); timer = undefined; }
      for (const entry of entries.values()) {
        if (entry.state.status !== "loading" || !entry.operation?.cancel) continue;
        const operation = entry.operation;
        entry.operation = undefined;
        publish(entry, { status: "pending" });
        try { void operation.cancel!().catch(() => {}); } catch {}
      }
      let released = false;
      return () => {
        if (released) return;
        released = true;
        foregroundRequests--;
        schedule();
      };
    },
    subscribe(file: AudioFileRecord, listener: Listener) {
      const key = thumbnailKey(file);
      let entry = entries.get(key);
      if (!entry) {
        const saved = cache.get(key);
        cache.delete(key);
        if (saved && saved.expires > Date.now()) cache.set(key, saved);
        entry = { file, state: saved && saved.expires > Date.now() ? saved.state : { status: "pending" }, expires: saved?.expires ?? 0, listeners: new Set() };
        entries.set(key, entry);
      } else if ((entry.state.status === "ready" || entry.state.status === "error") && entry.expires <= Date.now()) {
        cache.delete(key);
        publish(entry, { status: "pending" });
      }
      entry.listeners.add(listener);
      listener(entry.state);
      schedule();
      const subscribed = entry;
      return () => {
        subscribed.listeners.delete(listener);
        if (subscribed.listeners.size || entries.get(key) !== subscribed) return;
        entries.delete(key);
        if (subscribed.state.status === "loading") void subscribed.operation?.cancel?.().catch(() => {});
        if (!entries.size && timer !== undefined) { clearTimeout(timer); timer = undefined; }
      };
    },
  };
}

const queues = new WeakMap<DesktopApi, ReturnType<typeof createThumbnailQueue>>();
export function thumbnailQueue(api: DesktopApi) {
  let queue = queues.get(api);
  if (!queue) { queue = createThumbnailQueue(api); queues.set(api, queue); }
  return queue;
}

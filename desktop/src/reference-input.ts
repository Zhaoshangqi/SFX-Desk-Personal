import type { ReferenceJob } from "./contracts";
import type { DesktopApi } from "./lib/backend";
import { referenceRetirement } from "./reference-lifetime";

const MAX_FILE_BYTES = 30 * 1024 * 1024;
const MAX_CHUNK_BYTES = 196608;
const MAX_RPC_BYTES = 1024 * 1024;
const OPERATION_TIMEOUT_MS = 30000;

type UploadOptions = { signal?: AbortSignal; onProgress?: (uploadedBytes: number, totalBytes: number) => void };
type Request = NonNullable<DesktopApi["request"]>;

function abortError() { return new DOMException("Reference upload aborted", "AbortError"); }
function checkpoint(signal?: AbortSignal) { if (signal?.aborted) throw abortError(); }
function identifier(value: unknown): value is string { return typeof value === "string" && /^[A-Za-z0-9_-]{1,256}$/.test(value); }
function record(value: unknown, label: string): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error(`Invalid ${label} protocol response`);
  return value as Record<string, unknown>;
}

function referenceJob(value: unknown): ReferenceJob {
  const result = record(value, "reference job");
  if (!identifier(result.id) || typeof result.state !== "string" || !["queued", "running", "cancelling", "completed", "failed", "cancelled"].includes(result.state)) {
    throw new Error("Invalid reference job protocol response");
  }
  return result as unknown as ReferenceJob;
}

function observe<Result>(promise: Promise<Result>, resolve: (result: Result) => void, reject: (reason: unknown) => void): () => void {
  let callbacks: { resolve: typeof resolve; reject: typeof reject } | undefined = { resolve, reject };
  void promise.then((result) => callbacks?.resolve(result), (reason: unknown) => callbacks?.reject(reason));
  return () => { callbacks = undefined; };
}

function rpc(request: Request, method: string, params: Record<string, unknown>, signal?: AbortSignal): Promise<unknown> {
  checkpoint(signal);
  const frame = JSON.stringify({ version: 1, id: "0".repeat(36), method, params }) + "\n";
  if (new TextEncoder().encode(frame).length >= MAX_RPC_BYTES) throw new Error("Reference upload RPC exceeds 1 MiB protocol limit");
  return new Promise((resolve, reject) => {
    let active = true;
    let detach = () => {};
    const finish = (success: boolean, value: unknown) => {
      if (!active) return;
      active = false;
      clearTimeout(timer);
      signal?.removeEventListener("abort", cancel);
      detach();
      if (success) resolve(value); else reject(value);
    };
    const cancel = () => finish(false, abortError());
    const timer = setTimeout(() => finish(false, new Error(`${method} timed out${method === "begin_reference_upload" ? "; upload token is unknown" : ""}`)), OPERATION_TIMEOUT_MS);
    signal?.addEventListener("abort", cancel, { once: true });
    if (signal?.aborted) { cancel(); return; }
    try {
      detach = observe(request(method, params), (result) => finish(true, result), (reason) => finish(false, reason));
      if (!active) detach();
    } catch (reason) { finish(false, reason); }
  });
}

export function validateReferenceFile(file: File): File {
  if (!(file instanceof File)) throw new Error("Select a browser File, not a path or URL");
  const invalidUnicode = /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/.test(file.name);
  const device = /^(CON|PRN|AUX|NUL|CLOCK\$|CONIN\$|CONOUT\$|COM[1-9¹²³]|LPT[1-9¹²³])$/i.test(file.name.split(".")[0].replace(/ +$/, ""));
  if (file.name.lastIndexOf(".") <= 0 || !/\.(wav|mp3|flac|aif|aiff|ogg)$/i.test(file.name) || /[<>:"/\\|?*\x00-\x1f\x7f-\x9f]/.test(file.name) || file.name.length > 255 || invalidUnicode || device) {
    throw new Error("Reference File requires a valid WAV/MP3/FLAC/AIF/AIFF/OGG leaf name");
  }
  if (!Number.isSafeInteger(file.size) || file.size <= 0 || file.size > MAX_FILE_BYTES) throw new Error("Reference File must contain 1 byte to 30 MiB");
  return file;
}

export function selectReferenceFile(files: ArrayLike<File> | null | undefined): File {
  if (!files || files.length !== 1) throw new Error("Select exactly one reference File");
  return validateReferenceFile(files[0]);
}

function readChunk(blob: Blob, signal?: AbortSignal): Promise<ArrayBuffer> {
  checkpoint(signal);
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    let active = true;
    const finish = (result?: ArrayBuffer, reason?: unknown) => {
      if (!active) return;
      active = false;
      clearTimeout(timer);
      signal?.removeEventListener("abort", cancel);
      reader.onload = null; reader.onerror = null; reader.onabort = null;
      try { if (reader.readyState === 1) reader.abort(); }
      catch (error) { reject(error); return; }
      if (result) resolve(result); else reject(reason);
    };
    const cancel = () => finish(undefined, abortError());
    const timer = setTimeout(() => finish(undefined, new Error("Reference FileReader timed out")), OPERATION_TIMEOUT_MS);
    signal?.addEventListener("abort", cancel, { once: true });
    reader.onload = () => {
      if (!active) return;
      const result = reader.result;
      if (!(result instanceof ArrayBuffer) || result.byteLength !== blob.size) finish(undefined, new Error("Invalid FileReader chunk byte length"));
      else finish(result);
    };
    reader.onerror = () => finish(undefined, reader.error ?? new Error("Reference File read failed"));
    reader.onabort = cancel;
    if (signal?.aborted) { cancel(); return; }
    try { reader.readAsArrayBuffer(blob); } catch (reason) { finish(undefined, reason); }
  });
}

export async function uploadReferenceFile(
  api: Pick<DesktopApi, "request">,
  file: File,
  { signal, onProgress }: UploadOptions = {},
): Promise<{ uploadToken: string; job: ReferenceJob }> {
  validateReferenceFile(file);
  checkpoint(signal);
  if (typeof api.request !== "function") throw new Error("Reference upload RPC is unavailable");
  const request = api.request.bind(api);
  const fileName = file.name;
  const size = file.size;
  let token: string | undefined;
  try {
    const upload = record(await rpc(request, "begin_reference_upload", { file_name: fileName, size }), "begin");
    if (!identifier(upload.token)) throw new Error("Invalid begin upload token");
    token = upload.token;
    checkpoint(signal);
    if (upload.size !== size || upload.fileName !== fileName || typeof upload.chunkBytes !== "number" || !Number.isSafeInteger(upload.chunkBytes) || upload.chunkBytes <= 0 || upload.chunkBytes > MAX_CHUNK_BYTES) {
      throw new Error("Invalid begin upload protocol metadata");
    }
    onProgress?.(0, size);
    for (let offset = 0; offset < size;) {
      checkpoint(signal);
      const end = Math.min(offset + upload.chunkBytes, size);
      const slice = file.slice(offset, end);
      if (slice.size !== end - offset) throw new Error("Invalid reference File slice byte length");
      const bytes = new Uint8Array(await readChunk(slice, signal));
      checkpoint(signal);
      let binary = "";
      for (const byte of bytes) binary += String.fromCharCode(byte);
      const accepted = record(await rpc(request, "append_reference_upload", { token, offset, data: btoa(binary) }, signal), "append");
      checkpoint(signal);
      if (!Number.isSafeInteger(accepted.offset) || accepted.offset !== end || (accepted.token !== undefined && accepted.token !== token)) throw new Error("Invalid append acknowledgement offset or token");
      offset = end;
      onProgress?.(offset, size);
    }
    const sealed = record(await rpc(request, "seal_reference_upload", { token }, signal), "seal");
    checkpoint(signal);
    if (sealed.token !== token || sealed.fileName !== fileName || sealed.size !== size || typeof sealed.path !== "string" || !sealed.path || sealed.path.length > 32768 || typeof sealed.sha256 !== "string" || !/^[a-f0-9]{64}$/i.test(sealed.sha256)) {
      throw new Error("Invalid seal upload protocol descriptor");
    }
    const job = referenceJob(await rpc(request, "start_reference_upload", { token }, signal));
    checkpoint(signal);
    return { uploadToken: token, job };
  } catch (reason) {
    if (token) {
      const retryCleanup = referenceRetirement(request, { token });
      try { await retryCleanup(); }
      catch (cleanup) {
        const cleanupError = cleanup instanceof Error ? cleanup : new Error(String(cleanup));
        throw Object.assign(new AggregateError([reason, cleanupError], `Reference upload failed; cleanup failed: ${cleanupError.message}`, { cause: reason }), { uploadToken: token, retryCleanup });
      }
    }
    throw reason;
  }
}

import { afterEach, describe, expect, it, vi } from "vitest";
import type { DesktopApi } from "./lib/backend";
import type { ReferenceJob } from "./contracts";
import { selectReferenceFile, uploadReferenceFile, validateReferenceFile } from "./reference-input";

const chunkBytes = 196608;
const maxBytes = 30 * 1024 * 1024;
const job: ReferenceJob = { id: "own-job", state: "queued" };
const token = "own-token";

function deferred<Result>() {
  let resolve!: (value: Result) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<Result>((accept, fail) => { resolve = accept; reject = fail; });
  return { promise, resolve, reject };
}

function fixture(size = chunkBytes * 2 + 17, name = "参考.WAV") {
  const bytes = Uint8Array.from({ length: size }, (_, index) => (index * 31) % 256);
  const file = new File([bytes], name, { type: "application/octet-stream" });
  return { file, bytes };
}

function server(file: File) {
  const chunks: Uint8Array[] = [];
  let offset = 0;
  const response = async (method: string, params: Record<string, unknown> = {}): Promise<unknown> => {
    if (method === "begin_reference_upload") return { token, chunkBytes, size: file.size, fileName: file.name };
    if (method === "append_reference_upload") {
      expect(params.token).toBe(token);
      expect(params.offset).toBe(offset);
      expect(typeof params.data).toBe("string");
      const binary = atob(params.data as string);
      const chunk = Uint8Array.from(binary, (character) => character.charCodeAt(0));
      expect(chunk.length).toBeGreaterThan(0);
      expect(chunk.length).toBeLessThanOrEqual(chunkBytes);
      chunks.push(chunk);
      offset += chunk.length;
      return { offset };
    }
    if (method === "seal_reference_upload") return { token, path: "E:\\owned-cache\\staged.wav", fileName: file.name, size: file.size, sha256: "a".repeat(64) };
    if (method === "start_reference_upload") return job;
    if (method === "release_reference_upload") return { released: true, pending: false, jobId: null };
    if (method === "cancel_external_reference") return { ...job, state: "cancelled", cancelRequested: true };
    throw new Error(`Unexpected RPC ${method}`);
  };
  const request = vi.fn(response);
  const api = { request } as unknown as Pick<DesktopApi, "request">;
  return { api, request, response, chunks };
}

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); vi.useRealTimers(); });

describe("reference File selection boundary", () => {
  it("uses the Windows UTF-16 leaf limit rather than UTF-8 bytes", () => {
    const chinese = new File(["x"], "声".repeat(100) + ".wav");
    expect(validateReferenceFile(chinese)).toBe(chinese);
    expect(() => validateReferenceFile(new File(["x"], "😀".repeat(128) + ".wav"))).toThrow();
  });
  it.each(["CON.wav", "LPT1.aif", "aux.test.wav", "bad<.wav", "bad>.wav", 'bad".wav', "bad|.wav", "bad?.wav", "bad*.wav", "bad\u0085.wav"])("rejects Windows forbidden leaf %s", (name) => {
    expect(() => validateReferenceFile(new File(["x"], name))).toThrow();
  });
  it("rejects an unpaired surrogate in a supplied File name", () => {
    const file = new File(["x"], "a.wav"); Object.defineProperty(file, "name", { value: "bad\ud800.wav" });
    expect(() => validateReferenceFile(file)).toThrow();
  });
  it.each(["wav", "MP3", "flac", "aif", "AIFF", "ogg"])("accepts the %s suffix without trusting MIME", (suffix) => {
    const file = new File(["sound"], `参考.${suffix}`, { type: "text/plain" });
    expect(validateReferenceFile(file)).toBe(file);
    expect(selectReferenceFile({ 0: file, length: 1 })).toBe(file);
  });

  it.each(["sound.wav.exe", "sound", ".wav", "https://example.org/a.wav", "E:\\sound.wav", "../sound.wav", "bad\u0000.wav", "x".repeat(256) + ".wav"])("rejects invalid leaf name %s", (name) => {
    expect(() => validateReferenceFile(new File(["x"], name))).toThrow();
  });

  it.each([0, -1, 1.5, NaN, Infinity, true, "1", maxBytes + 1])("rejects invalid byte size %s", (size) => {
    const file = new File(["x"], "sound.wav");
    Object.defineProperty(file, "size", { value: size });
    expect(() => validateReferenceFile(file)).toThrow();
  });

  it("accepts exactly 30 MiB", () => {
    const file = new File(["x"], "sound.wav");
    Object.defineProperty(file, "size", { value: maxBytes });
    expect(validateReferenceFile(file)).toBe(file);
  });

  it("rejects empty/multiple selection and non-File values without reading text or URLs", () => {
    const { file } = fixture(1);
    for (const files of [null, undefined, [], [file, file], ["https://example.org/sound.wav"], [{ name: "sound.wav", size: 1 }]]) {
      expect(() => selectReferenceFile(files as ArrayLike<File>)).toThrow();
    }
  });
});

describe("bounded reference upload", () => {
  it("sends byte-exact ordered base64 slices, acknowledged progress, seal/start, and retains its token", async () => {
    const { file, bytes } = fixture();
    const { api, request, chunks } = server(file);
    const slice = vi.spyOn(file, "slice");
    const read = vi.spyOn(FileReader.prototype, "readAsArrayBuffer");
    const forbidden = vi.fn(() => { throw new Error("Not an input authority"); });
    for (const name of ["path", "webkitRelativePath", "arrayBuffer", "text", "stream"]) Object.defineProperty(file, name, { get: forbidden });
    const onProgress = vi.fn();
    await expect(uploadReferenceFile(api, file, { onProgress })).resolves.toEqual({ uploadToken: token, job });
    expect(forbidden).not.toHaveBeenCalled();
    expect(slice.mock.calls.map((arguments_) => arguments_.slice(0, 2))).toEqual([[0, chunkBytes], [chunkBytes, chunkBytes * 2], [chunkBytes * 2, bytes.length]]);
    expect(read.mock.calls.map(([blob]) => blob.size)).toEqual([chunkBytes, chunkBytes, 17]);
    const reconstructed = new Uint8Array(bytes.length);
    let position = 0;
    for (const chunk of chunks) { reconstructed.set(chunk, position); position += chunk.length; }
    expect(reconstructed).toEqual(bytes);
    expect(request.mock.calls.map(([method]) => method)).toEqual(["begin_reference_upload", "append_reference_upload", "append_reference_upload", "append_reference_upload", "seal_reference_upload", "start_reference_upload"]);
    expect(request).toHaveBeenCalledWith("begin_reference_upload", { file_name: file.name, size: file.size });
    expect(request).toHaveBeenCalledWith("seal_reference_upload", { token });
    expect(request).toHaveBeenCalledWith("start_reference_upload", { token });
    expect(onProgress.mock.calls).toEqual([[0, bytes.length], [chunkBytes, bytes.length], [chunkBytes * 2, bytes.length], [bytes.length, bytes.length]]);
    for (const [method, params] of request.mock.calls) {
      const frame = JSON.stringify({ version: 1, id: "0".repeat(36), method, params }) + "\n";
      expect(new TextEncoder().encode(frame).length).toBeLessThan(1024 * 1024);
    }
  });

  it("does not read or send invalid files or begin without an RPC API", async () => {
    const { api, request } = server(fixture(1).file);
    await expect(uploadReferenceFile(api, new File([], "empty.wav"))).rejects.toThrow();
    expect(request).not.toHaveBeenCalled();
    const read = vi.spyOn(FileReader.prototype, "readAsArrayBuffer");
    await expect(uploadReferenceFile({}, fixture(1).file)).rejects.toThrow();
    expect(read).not.toHaveBeenCalled();
  });

  it("waits for acknowledgement before reading the next chunk or reporting its bytes", async () => {
    const { file } = fixture(chunkBytes + 1);
    const { api, request, response } = server(file);
    const acknowledgement = deferred<unknown>();
    request.mockImplementation((method, params) => method === "append_reference_upload" && params?.offset === 0 ? acknowledgement.promise : response(method, params));
    const read = vi.spyOn(FileReader.prototype, "readAsArrayBuffer");
    const onProgress = vi.fn();
    const operation = uploadReferenceFile(api, file, { onProgress });
    void operation.catch(() => undefined);
    await vi.waitFor(() => expect(request).toHaveBeenCalledWith("append_reference_upload", expect.objectContaining({ offset: 0 })));
    expect(read).toHaveBeenCalledTimes(1);
    expect(onProgress.mock.calls).toEqual([[0, file.size]]);
    request.mockImplementation(response);
    await response("append_reference_upload", request.mock.calls[1][1]);
    acknowledgement.resolve({ offset: chunkBytes });
    await operation;
    expect(read).toHaveBeenCalledTimes(2);
  });
});

describe("upload protocol validation and cleanup", () => {
  it.each([
    { chunkBytes: 0 }, { chunkBytes: -1 }, { chunkBytes: 1.5 }, { chunkBytes: true },
    { chunkBytes: "196608" }, { chunkBytes: chunkBytes + 1 }, { chunkBytes: Infinity },
    { size: 2 }, { size: "1" }, { fileName: "different.wav" },
  ])("rejects malformed begin metadata and releases its known token: %j", async (override) => {
    const { file } = fixture(1);
    const { api, request, response } = server(file);
    request.mockImplementation(async (method, params) => method === "begin_reference_upload" ? { token, chunkBytes, size: file.size, fileName: file.name, ...override } : response(method, params));
    const read = vi.spyOn(FileReader.prototype, "readAsArrayBuffer");
    await expect(uploadReferenceFile(api, file)).rejects.toThrow(/begin|protocol/i);
    expect(read).not.toHaveBeenCalled();
    expect(request).toHaveBeenLastCalledWith("release_reference_upload", { token });
  });

  it.each([null, "", "x".repeat(257), "../foreign"])("rejects invalid token authority without sending it back: %j", async (invalidToken) => {
    const { file } = fixture(1);
    const { api, request } = server(file);
    request.mockResolvedValue({ token: invalidToken, chunkBytes, size: file.size, fileName: file.name });
    await expect(uploadReferenceFile(api, file)).rejects.toThrow(/token|protocol/i);
    expect(request).toHaveBeenCalledTimes(1);
  });

  it.each([undefined, null, -1, 0, 0.5, 2, "1", true, NaN, Infinity])("rejects non-exact append offset %s without retry or progress", async (offset) => {
    const { file } = fixture(1);
    const { api, request, response } = server(file);
    let appends = 0;
    request.mockImplementation(async (method, params) => {
      if (method === "append_reference_upload") {
        if (++appends > 1) throw new Error("Unexpected automatic retry");
        return { offset };
      }
      return response(method, params);
    });
    const onProgress = vi.fn();
    await expect(uploadReferenceFile(api, file, { onProgress })).rejects.toThrow(/offset|acknowledgement|protocol/i);
    expect(appends).toBe(1);
    expect(onProgress.mock.calls).toEqual([[0, 1]]);
    expect(request).toHaveBeenLastCalledWith("release_reference_upload", { token });
    expect(request.mock.calls.some(([method]) => method === "seal_reference_upload")).toBe(false);
  });

  it.each([{ token: "foreign" }, { fileName: "foreign.wav" }, { size: 2 }, { path: "" }, { sha256: "not-a-sha" }])("rejects mismatched seal descriptor %j before start", async (override) => {
    const { file } = fixture(1);
    const { api, request, response } = server(file);
    request.mockImplementation(async (method, params) => {
      const result = await response(method, params);
      return method === "seal_reference_upload" ? { ...(result as object), ...override } : result;
    });
    await expect(uploadReferenceFile(api, file)).rejects.toThrow(/seal|protocol/i);
    expect(request.mock.calls.some(([method]) => method === "start_reference_upload")).toBe(false);
    expect(request).toHaveBeenLastCalledWith("release_reference_upload", { token });
  });

  it("honors a smaller valid server chunk limit", async () => {
    const { file, bytes } = fixture(7);
    const { api, request, response, chunks } = server(file);
    request.mockImplementation(async (method, params) => method === "begin_reference_upload" ? { token, chunkBytes: 3, size: file.size, fileName: file.name } : response(method, params));
    await uploadReferenceFile(api, file);
    expect(chunks).toEqual([bytes.slice(0, 3), bytes.slice(3, 6), bytes.slice(6)]);
  });

  it("rejects an acknowledgement for a different token", async () => {
    const { file } = fixture(1);
    const { api, request, response } = server(file);
    request.mockImplementation((method, params) => method === "append_reference_upload" ? Promise.resolve({ token: "foreign", offset: 1 }) : response(method, params));
    await expect(uploadReferenceFile(api, file)).rejects.toThrow(/acknowledgement/i);
    expect(request).toHaveBeenLastCalledWith("release_reference_upload", { token });
  });

  it("rejects an oversized slice before reading it", async () => {
    const { file } = fixture(1);
    const { api, request } = server(file);
    vi.spyOn(file, "slice").mockReturnValue(new Blob([new Uint8Array(chunkBytes + 1)]));
    const read = vi.spyOn(FileReader.prototype, "readAsArrayBuffer");
    await expect(uploadReferenceFile(api, file)).rejects.toThrow(/slice/i);
    expect(read).not.toHaveBeenCalled();
    expect(request).toHaveBeenLastCalledWith("release_reference_upload", { token });
  });

  it.each(["append_reference_upload", "seal_reference_upload", "start_reference_upload"])("releases on %s failure without automatic retry", async (failureMethod) => {
    const { file } = fixture(1);
    const { api, request, response } = server(file);
    request.mockImplementation((method, params) => method === failureMethod ? Promise.reject(new Error("RPC failed")) : response(method, params));
    await expect(uploadReferenceFile(api, file)).rejects.toThrow("RPC failed");
    expect(request.mock.calls.filter(([method]) => method === failureMethod)).toHaveLength(1);
    expect(request).toHaveBeenLastCalledWith("release_reference_upload", { token });
  });

  it("recovers a lost start response by releasing, then cancels only the job revealed by that token", async () => {
    const { file } = fixture(1);
    const { api, request, response } = server(file);
    request.mockImplementation((method, params) => {
      if (method === "start_reference_upload") return Promise.reject(new Error("lost start response"));
      if (method === "release_reference_upload") return Promise.resolve({ released: false, pending: true, jobId: job.id });
      return response(method, params);
    });
    await expect(uploadReferenceFile(api, file)).rejects.toThrow("lost start response");
    expect(request.mock.calls.slice(-2)).toEqual([["release_reference_upload", { token }], ["cancel_external_reference", { job_id: job.id }]]);
  });

  it.each(["release", "cancel", "receipt", "missing-job", "cancel-receipt"])("surfaces %s cleanup failure with original error and token", async (failure) => {
    const { file } = fixture(1);
    const { api, request, response } = server(file);
    request.mockImplementation((method, params) => {
      if (method === "start_reference_upload") return Promise.reject(new Error("lost start response"));
      if (method === "release_reference_upload") {
        if (failure === "release") return Promise.reject(new Error("release refused"));
        if (failure === "receipt") return Promise.resolve({ released: false, pending: false });
        return Promise.resolve({ released: false, pending: true, jobId: failure === "missing-job" ? null : job.id });
      }
      if (method === "cancel_external_reference" && failure === "cancel") return Promise.reject(new Error("cancel refused"));
      if (method === "cancel_external_reference" && failure === "cancel-receipt") return Promise.resolve({ id: "unrelated-job", state: "cancelled" });
      return response(method, params);
    });
    const failureResult = await uploadReferenceFile(api, file).catch((reason: unknown) => reason);
    expect(failureResult).toBeInstanceOf(AggregateError);
    expect(failureResult).toMatchObject({ uploadToken: token, message: expect.stringMatching(/cleanup/i), errors: [expect.objectContaining({ message: "lost start response" }), expect.any(Error)] });
    if (failure === "missing-job") expect(request.mock.calls.some(([method]) => method === "cancel_external_reference")).toBe(false);
  });

  it("captures the original RPC receiver even if the API's request is replaced", async () => {
    const { file } = fixture(1);
    const { api, request, response } = server(file);
    const replacement = vi.fn();
    request.mockImplementation(function (this: unknown, method, params) {
      expect(this).toBe(api);
      if (method === "begin_reference_upload") api.request = replacement;
      return response(method, params);
    });
    await uploadReferenceFile(api, file);
    expect(replacement).not.toHaveBeenCalled();
    expect(request).toHaveBeenLastCalledWith("start_reference_upload", { token });
  });
});

function controlledReaders() {
  const readers: FileReader[] = [];
  vi.spyOn(FileReader.prototype, "readAsArrayBuffer").mockImplementation(function (this: FileReader) {
    Object.defineProperty(this, "readyState", { configurable: true, value: 1 });
    readers.push(this);
  });
  const abort = vi.spyOn(FileReader.prototype, "abort").mockImplementation(function (this: FileReader) {
    Object.defineProperty(this, "readyState", { configurable: true, value: 2 });
    this.onabort?.call(this, new ProgressEvent("abort") as ProgressEvent<FileReader>);
  });
  const complete = (reader: FileReader, bytes = new Uint8Array([0])) => {
    Object.defineProperty(reader, "result", { configurable: true, value: bytes.buffer });
    Object.defineProperty(reader, "readyState", { configurable: true, value: 2 });
    reader.onload?.call(reader, new ProgressEvent("load") as ProgressEvent<FileReader>);
  };
  return { readers, abort, complete };
}

async function flush() { for (let iteration = 0; iteration < 24; iteration++) await Promise.resolve(); }

describe("upload cancellation and bounded lifetimes", () => {
  it("does not finish lost-start cleanup on cancelRequested until its own job is terminal", async () => {
    vi.useFakeTimers(); const { readers, complete } = controlledReaders(); const { file } = fixture(1); const { api, request, response } = server(file);
    let terminal = false; let outcome: unknown;
    request.mockImplementation((method, params) => {
      if (method === "start_reference_upload") return Promise.reject(new Error("lost start response"));
      if (method === "release_reference_upload") return Promise.resolve({ token, released: true, pending: true, jobId: job.id });
      if (method === "cancel_external_reference") return Promise.resolve({ ...job, state: "running", cancelRequested: true });
      if (method === "external_reference_status") return Promise.resolve({ ...job, state: terminal ? "cancelled" : "running", cancelRequested: true });
      return response(method, params);
    });
    void uploadReferenceFile(api, file).catch((reason: unknown) => { outcome = reason; });
    await flush(); complete(readers[0]); await flush(); expect(outcome).toBeUndefined();
    await vi.advanceTimersByTimeAsync(500); expect(outcome).toBeUndefined(); expect(request).toHaveBeenCalledWith("external_reference_status", { job_id: job.id });
    terminal = true; await vi.advanceTimersByTimeAsync(250); expect(outcome).toMatchObject({ message: "lost start response" }); expect(vi.getTimerCount()).toBe(0);
  });
  it("does not begin an already aborted upload", async () => {
    const { file } = fixture(1);
    const { api, request } = server(file);
    const controller = new AbortController();
    controller.abort();
    await expect(uploadReferenceFile(api, file, { signal: controller.signal })).rejects.toMatchObject({ name: "AbortError" });
    expect(request).not.toHaveBeenCalled();
  });

  it("aborts the current FileReader, releases, detaches listeners/timers and ignores stale load callbacks", async () => {
    vi.useFakeTimers();
    const { readers, abort, complete } = controlledReaders();
    const { file } = fixture(1);
    const { api, request } = server(file);
    const controller = new AbortController();
    const add = vi.spyOn(controller.signal, "addEventListener");
    const remove = vi.spyOn(controller.signal, "removeEventListener");
    const onProgress = vi.fn();
    const operation = uploadReferenceFile(api, file, { signal: controller.signal, onProgress });
    const failure = operation.catch((reason: unknown) => reason);
    await flush();
    const staleLoad = readers[0]?.onload;
    controller.abort();
    await flush();
    expect(abort).toHaveBeenCalledOnce();
    expect(await failure).toMatchObject({ name: "AbortError" });
    complete(readers[0]);
    staleLoad?.call(readers[0], new ProgressEvent("load") as ProgressEvent<FileReader>);
    await flush();
    expect(request.mock.calls).toEqual([["begin_reference_upload", { file_name: file.name, size: 1 }], ["release_reference_upload", { token }]]);
    expect(onProgress.mock.calls).toEqual([[0, 1]]);
    expect(readers[0].onload).toBeNull();
    expect(readers[0].onerror).toBeNull();
    expect(readers[0].onabort).toBeNull();
    expect(remove.mock.calls.filter(([event]) => event === "abort").length).toBe(add.mock.calls.filter(([event]) => event === "abort").length);
    expect(vi.getTimerCount()).toBe(0);
  });

  it("releases a begin token that arrives after cancellation without reading or reporting progress", async () => {
    vi.useFakeTimers();
    const { file } = fixture(1);
    const { api, request, response } = server(file);
    const begin = deferred<unknown>();
    request.mockImplementation((method, params) => method === "begin_reference_upload" ? begin.promise : response(method, params));
    const controller = new AbortController();
    const onProgress = vi.fn();
    const operation = uploadReferenceFile(api, file, { signal: controller.signal, onProgress });
    const failure = operation.catch((reason: unknown) => reason);
    controller.abort();
    begin.resolve({ token, chunkBytes, size: 1, fileName: file.name });
    await flush();
    expect(request).toHaveBeenLastCalledWith("release_reference_upload", { token });
    expect(await failure).toMatchObject({ name: "AbortError" });
    expect(onProgress).not.toHaveBeenCalled();
    expect(vi.getTimerCount()).toBe(0);
  });

  it.each(["append_reference_upload", "seal_reference_upload", "start_reference_upload"])("cancels during pending %s and ignores its late rejection", async (pendingMethod) => {
    vi.useFakeTimers();
    const { readers, complete } = controlledReaders();
    const { file } = fixture(1);
    const { api, request, response } = server(file);
    const pending = deferred<unknown>();
    request.mockImplementation((method, params) => {
      if (method === pendingMethod) return pending.promise;
      if (method === "release_reference_upload" && pendingMethod === "start_reference_upload") return Promise.resolve({ released: false, pending: true, jobId: job.id });
      return response(method, params);
    });
    const controller = new AbortController();
    const onProgress = vi.fn();
    const failure = uploadReferenceFile(api, file, { signal: controller.signal, onProgress }).catch((reason: unknown) => reason);
    await flush();
    complete(readers[0]);
    await flush();
    expect(request.mock.calls.some(([method]) => method === pendingMethod)).toBe(true);
    controller.abort();
    await flush();
    expect(request).toHaveBeenCalledWith("release_reference_upload", { token });
    expect(await failure).toMatchObject({ name: "AbortError" });
    const count = request.mock.calls.length;
    const progressCount = onProgress.mock.calls.length;
    pending.reject(new Error("obsolete RPC rejection"));
    await flush();
    expect(request).toHaveBeenCalledTimes(count);
    expect(onProgress).toHaveBeenCalledTimes(progressCount);
    expect(vi.getTimerCount()).toBe(0);
  });

  it.each(["begin_reference_upload", "append_reference_upload", "seal_reference_upload", "start_reference_upload", "reader", "release_reference_upload", "cancel_external_reference"])("bounds a permanently pending %s and leaves no timer or listener", async (pendingMethod) => {
    vi.useFakeTimers();
    const { readers, complete } = controlledReaders();
    const { file } = fixture(1);
    const { api, request, response } = server(file);
    const pending = deferred<unknown>();
    request.mockImplementation((method, params) => {
      if (method === pendingMethod) return pending.promise;
      if (["release_reference_upload", "cancel_external_reference"].includes(pendingMethod) && method === "start_reference_upload") return Promise.reject(new Error("lost start"));
      if (pendingMethod === "cancel_external_reference" && method === "release_reference_upload") return Promise.resolve({ released: false, pending: true, jobId: job.id });
      return response(method, params);
    });
    const controller = new AbortController();
    const add = vi.spyOn(controller.signal, "addEventListener");
    const remove = vi.spyOn(controller.signal, "removeEventListener");
    let outcome: unknown;
    void uploadReferenceFile(api, file, { signal: controller.signal }).then((result) => { outcome = result; }, (reason: unknown) => { outcome = reason; });
    await flush();
    if (readers[0] && pendingMethod !== "reader") complete(readers[0]);
    await flush();
    if (pendingMethod === "begin_reference_upload") controller.abort();
    await vi.advanceTimersByTimeAsync(120000);
    expect(outcome).toBeInstanceOf(Error);
    expect(outcome).toMatchObject({ message: expect.stringMatching(/timed out|timeout|cleanup/i) });
    if (pendingMethod !== "begin_reference_upload") expect(request).toHaveBeenCalledWith("release_reference_upload", { token });
    const count = request.mock.calls.length;
    pending.resolve({ token, chunkBytes, size: 1, fileName: file.name });
    await flush();
    expect(request).toHaveBeenCalledTimes(count);
    expect(remove.mock.calls.filter(([event]) => event === "abort").length).toBe(add.mock.calls.filter(([event]) => event === "abort").length);
    expect(vi.getTimerCount()).toBe(0);
  });
});

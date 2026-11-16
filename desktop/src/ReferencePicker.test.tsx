import { StrictMode } from "react";
import { act, cleanup, createEvent, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import ReferencePicker from "./ReferencePicker";
import { uploadReferenceFile } from "./reference-input";
import type { DesktopApi } from "./lib/backend";
import type { ExternalReference, ReferenceJob } from "./contracts";

vi.mock("./reference-input", async (original) => ({ ...await original<typeof import("./reference-input")>(), uploadReferenceFile: vi.fn() }));
const upload = vi.mocked(uploadReferenceFile);
const reference: ExternalReference = { version: 1, fileName: "door.wav", sha256: "a".repeat(64), modelSha256: "b".repeat(64), embeddingSpaceId: "clap-lora-v3", preprocessing: "clap-lora-v3-mean-10s-hop5-ffmpeg-v1", durationSeconds: 1, embedding: [1, ...Array(511).fill(0)] };
const completed: ReferenceJob = { id: "own-job", state: "completed", reference };
const file = () => new File(["sound"], "door.wav");
function deferred<Result>() {
  let resolve!: (value: Result) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<Result>((accept, fail) => { resolve = accept; reject = fail; });
  return { promise, resolve, reject };
}
function harness() {
  const request = vi.fn(async (method: string, _params?: Record<string, unknown>): Promise<unknown> => {
    if (method === "release_reference_upload") return { released: true, pending: false, jobId: null };
    if (method === "external_reference_status") return completed;
    if (method === "cancel_external_reference") return { id: completed.id, state: "cancelled" };
    throw new Error(`Unexpected ${method}`);
  });
  return { api: { request, toAssetUrl: (path: string) => path } as unknown as DesktopApi, request };
}
function open() { fireEvent.click(screen.getByRole("button", { name: "外部音频找相似" })); }
function choose(files = [file()]) { fireEvent.change(screen.getByLabelText("参考音频文件"), { target: { files } }); }
async function start() { await act(async () => { fireEvent.click(screen.getByRole("button", { name: "开始准备参考" })); }); }
async function prepare() { open(); choose(); await start(); }
beforeEach(() => { upload.mockReset(); upload.mockResolvedValue({ uploadToken: "own-token", job: completed }); vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {}); });
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.useRealTimers(); });

describe("reference modal File entry", () => {
  it("opens on demand with focus, traps Tab and returns focus on Escape", () => {
    render(<ReferencePicker api={harness().api} onActivate={vi.fn()} />);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument(); open();
    const dialog = screen.getByRole("dialog", { name: "外部音频参考" });
    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(screen.getByRole("button", { name: "选择参考音频" })).toHaveFocus();
    screen.getByRole("button", { name: "关闭参考窗口" }).focus();
    fireEvent.keyDown(dialog, { key: "Tab", shiftKey: true });
    expect(dialog.contains(document.activeElement)).toBe(true);
    fireEvent.keyDown(dialog, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "外部音频找相似" })).toHaveFocus();
  });
  it("requires explicit preparation and activation using the latest callback", async () => {
    const { api } = harness(); const old = vi.fn(); const current = vi.fn();
    const view = render(<ReferencePicker api={api} onActivate={old} />);
    open(); choose(); expect(upload).not.toHaveBeenCalled(); await start(); expect(old).not.toHaveBeenCalled();
    view.rerender(<ReferencePicker api={api} onActivate={current} disabled />);
    expect(screen.getByRole("button", { name: "搜索此参考的相似音效" })).toBeDisabled();
    view.rerender(<ReferencePicker api={api} onActivate={current} />);
    fireEvent.click(screen.getByRole("button", { name: "搜索此参考的相似音效" }));
    expect(current).toHaveBeenCalledWith(reference); expect(old).not.toHaveBeenCalled();
  });
  it("takes only File drops, shows valid drag feedback and never reads path/text", async () => {
    const { api } = harness(); render(<ReferencePicker api={api} onActivate={vi.fn()} />); open();
    const zone = screen.getByRole("group", { name: "参考音频投放区" });
    const selected = file(); const getData = vi.fn(() => { throw new Error("Not authority"); });
    Object.defineProperty(selected, "path", { get: getData });
    const dataTransfer = { files: [selected], items: [{ kind: "file" }], types: ["Files"], getData, dropEffect: "none" };
    fireEvent.dragOver(zone, { dataTransfer }); expect(zone).toHaveAttribute("data-drag", "valid");
    const drop = createEvent.drop(zone, { dataTransfer }); fireEvent(zone, drop); expect(drop.defaultPrevented).toBe(true);
    await start(); expect(upload.mock.calls[0][0]).toBe(api); expect(upload.mock.calls[0][1]).toBe(selected);
    expect(upload.mock.calls[0][2]).toMatchObject({ signal: expect.any(AbortSignal), onProgress: expect.any(Function) });
    expect(getData).not.toHaveBeenCalled();
  });
  it("rejects multiple/invalid files and text drops without touching organizer drags", () => {
    render(<ReferencePicker api={harness().api} onActivate={vi.fn()} />); open(); choose([file(), file()]);
    expect(screen.getByRole("alert")).toHaveTextContent(/exactly one/i); choose([new File(["x"], "bad.txt")]);
    expect(screen.getByRole("alert")).toHaveTextContent(/WAV/);
    const getData = vi.fn(); fireEvent.drop(screen.getByRole("group", { name: "参考音频投放区" }), { dataTransfer: { files: [], types: ["text/uri-list"], getData } });
    expect(getData).not.toHaveBeenCalled(); expect(upload).not.toHaveBeenCalled();
    const internal = createEvent.dragOver(document.body, { dataTransfer: { types: ["application/x-sfx-files"], files: [] } });
    fireEvent(document.body, internal); expect(internal.defaultPrevented).toBe(false);
  });
  it("suppresses outside file navigation without ingesting", () => {
    render(<ReferencePicker api={harness().api} onActivate={vi.fn()} />);
    const drop = createEvent.drop(document.body, { dataTransfer: { types: ["Files"], files: [file()] } });
    fireEvent(document.body, drop); expect(drop.defaultPrevented).toBe(true); expect(upload).not.toHaveBeenCalled();
  });
  it("shows acknowledged progress and cancels the upload's own signal", async () => {
    const pending = deferred<Awaited<ReturnType<typeof uploadReferenceFile>>>(); upload.mockReturnValue(pending.promise);
    render(<ReferencePicker api={harness().api} onActivate={vi.fn()} />); await prepare();
    await act(async () => { upload.mock.calls[0][2]?.onProgress?.(2, 5); });
    expect(screen.getByRole("progressbar", { name: "参考上传进度" })).toHaveAttribute("value", "2");
    fireEvent.click(screen.getByRole("button", { name: "取消参考准备" })); expect(upload.mock.calls[0][2]?.signal?.aborted).toBe(true);
    await act(async () => { pending.reject(new DOMException("aborted", "AbortError")); });
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
describe("reference resource ownership", () => {
  it.each(["replace", "unmount"])("releases retained token on %s", async (disposal) => {
    const { api, request } = harness(); const view = render(<ReferencePicker api={api} onActivate={vi.fn()} />); await prepare();
    expect(request).not.toHaveBeenCalled();
    if (disposal === "replace") choose([new File(["new"], "new.wav")]);
    if (disposal === "unmount") view.unmount();
    await waitFor(() => expect(request).toHaveBeenCalledExactlyOnceWith("release_reference_upload", { token: "own-token" }));
  });
  it("release reveals and cancels only its active job", async () => {
    const { api, request } = harness();
    request.mockResolvedValueOnce({ released: false, pending: true, jobId: "own-job" }).mockResolvedValue({ id: "own-job", state: "cancelled" });
    upload.mockResolvedValue({ uploadToken: "own-token", job: { id: "own-job", state: "running" } });
    const view = render(<ReferencePicker api={api} onActivate={vi.fn()} />); await prepare(); view.unmount();
    await waitFor(() => expect(request.mock.calls).toEqual([["release_reference_upload", { token: "own-token" }], ["cancel_external_reference", { job_id: "own-job" }]]));
  });
  it.each([false, true])("API-generation remount discards late result even with API reuse: %s", async (reuse) => {
    const old = harness(); const current = harness(); const pending = deferred<Awaited<ReturnType<typeof uploadReferenceFile>>>(); upload.mockReturnValueOnce(pending.promise);
    const view = render(<ReferencePicker api={old.api} onActivate={vi.fn()} />); await prepare();
    view.rerender(<ReferencePicker api={current.api} onActivate={vi.fn()} />); if (reuse) view.rerender(<ReferencePicker api={old.api} onActivate={vi.fn()} />);
    await act(async () => { pending.resolve({ uploadToken: "late-token", job: completed }); });
    expect(old.request).toHaveBeenCalledExactlyOnceWith("release_reference_upload", { token: "late-token" }); expect(current.request).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument(); open(); expect(screen.queryByRole("button", { name: "搜索此参考的相似音效" })).not.toBeInTheDocument();
  });
  it("ignores obsolete progress/failure after a new selection", async () => {
    const pending = deferred<Awaited<ReturnType<typeof uploadReferenceFile>>>(); upload.mockReturnValueOnce(pending.promise);
    render(<ReferencePicker api={harness().api} onActivate={vi.fn()} />); await prepare(); choose([new File(["new"], "new.wav")]);
    await act(async () => { upload.mock.calls[0][2]?.onProgress?.(4, 5); pending.reject(new Error("obsolete")); });
    expect(screen.getByText("new.wav")).toBeVisible(); expect(screen.queryByRole("progressbar")).not.toBeInTheDocument(); expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
  it("polls its job, retries only explicitly, and disposes timers", async () => {
    vi.useFakeTimers(); const { api, request } = harness(); upload.mockResolvedValue({ uploadToken: "own-token", job: { id: "own-job", state: "running" } });
    request.mockRejectedValueOnce(new Error("status unavailable")).mockResolvedValueOnce(completed).mockResolvedValue({ released: true, pending: false, jobId: null });
    render(<ReferencePicker api={api} onActivate={vi.fn()} />); await prepare(); await act(async () => { await vi.advanceTimersByTimeAsync(300); });
    expect(request).toHaveBeenCalledExactlyOnceWith("external_reference_status", { job_id: "own-job" }); expect(screen.getByRole("alert")).toHaveTextContent("status unavailable");
    fireEvent.click(screen.getByRole("button", { name: "重试读取准备状态" })); await act(async () => { await vi.advanceTimersByTimeAsync(300); });
    expect(screen.getByRole("button", { name: "搜索此参考的相似音效" })).toBeEnabled(); fireEvent.click(screen.getByRole("button", { name: "关闭参考窗口" }));
    await act(async () => { await vi.advanceTimersByTimeAsync(0); }); expect(vi.getTimerCount()).toBe(0);
  });
  it("surfaces cleanup failure after replacement", async () => {
    const { api, request } = harness(); request.mockRejectedValue(new Error("release refused"));
    render(<ReferencePicker api={api} onActivate={vi.fn()} />); await prepare(); choose([new File(["new"], "new.wav")]);
    expect(await screen.findByRole("alert")).toHaveTextContent("release refused");
  });
  it.each(["uploading", "running", "completed"])("close/reopen preserves %s preparation without release or activation", async (phase) => {
    const { api, request } = harness(); const activate = vi.fn(); const pending = deferred<Awaited<ReturnType<typeof uploadReferenceFile>>>();
    if (phase === "uploading") upload.mockReturnValueOnce(pending.promise);
    if (phase === "running") upload.mockResolvedValueOnce({ uploadToken: "own-token", job: { id: "own-job", state: "running" } });
    render(<ReferencePicker api={api} onActivate={activate} />); await prepare();
    fireEvent.click(screen.getByRole("button", { name: "关闭参考窗口" }));
    expect(upload.mock.calls[0][2]?.signal?.aborted).toBe(false);
    expect(request.mock.calls.some(([method]) => method === "release_reference_upload")).toBe(false);
    if (phase === "uploading") await act(async () => { pending.resolve({ uploadToken: "own-token", job: completed }); });
    open(); expect(screen.getByText("door.wav")).toBeVisible();
    if (phase === "running") expect(screen.getByRole("button", { name: "取消参考准备" })).toBeEnabled();
    else expect(screen.getByRole("button", { name: "搜索此参考的相似音效" })).toBeEnabled();
    expect(activate).not.toHaveBeenCalled();
  });
  it("preserves the native chooser path alternative with explicit preparation", async () => {
    const { api, request } = harness(); api.chooseReference = vi.fn().mockResolvedValue("E:\\native.wav"); request.mockResolvedValue(completed);
    render(<ReferencePicker api={api} onActivate={vi.fn()} />); open();
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "选择参考音频" })); });
    expect(api.chooseReference).toHaveBeenCalledOnce(); expect(request).not.toHaveBeenCalled(); await start();
    expect(request).toHaveBeenCalledExactlyOnceWith("start_external_reference", { path: "E:\\native.wav" }); expect(upload).not.toHaveBeenCalled();
  });
  it("does not claim cancellation or enable replacement start before cleanup is acknowledged", async () => {
    const pending = deferred<unknown>(); const { api, request } = harness(); request.mockReturnValueOnce(pending.promise);
    upload.mockResolvedValueOnce({ uploadToken: "own-token", job: { id: "own-job", state: "running" } });
    render(<ReferencePicker api={api} onActivate={vi.fn()} />); await prepare();
    fireEvent.click(screen.getByRole("button", { name: "取消参考准备" }));
    expect(screen.getByRole("status")).toHaveTextContent("正在取消"); expect(screen.getByRole("button", { name: "开始准备参考" })).toBeDisabled();
    await act(async () => { pending.reject(new Error("cleanup refused")); });
    expect(screen.getByRole("alert")).toHaveTextContent("cleanup refused"); expect(screen.queryByText("已取消准备")).not.toBeInTheDocument();
  });
  it("does not let a stale native picker clear a newer picker after File replacement", async () => {
    const first = deferred<string | null>(); const second = deferred<string | null>(); const { api } = harness();
    api.chooseReference = vi.fn().mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);
    render(<ReferencePicker api={api} onActivate={vi.fn()} />); open();
    fireEvent.click(screen.getByRole("button", { name: "选择参考音频" })); choose();
    fireEvent.click(screen.getByRole("button", { name: "选择参考音频" }));
    await act(async () => { first.resolve("E:\\obsolete.wav"); });
    expect(screen.getByRole("button", { name: "选择参考音频" })).toBeDisabled();
    await act(async () => { second.resolve(null); });
    expect(screen.getByRole("button", { name: "选择参考音频" })).toBeEnabled();
  });
  it.each(["cancel", "replace"])("serializes %s against terminal status, not just cancelRequested", async (action) => {
    vi.useFakeTimers(); const { api, request } = harness();
    upload.mockResolvedValueOnce({ uploadToken: "own-token", job: { id: "own-job", state: "running" } });
    let terminal = false;
    request.mockImplementation(async (method) => {
      if (method === "release_reference_upload") return { released: true, pending: true, jobId: "own-job" };
      if (method === "cancel_external_reference") return { id: "own-job", state: "running", cancelRequested: true };
      if (method === "external_reference_status") return { id: "own-job", state: terminal ? "cancelled" : "running", cancelRequested: true };
      throw new Error(`Unexpected ${method}`);
    });
    render(<ReferencePicker api={api} onActivate={vi.fn()} />); await prepare();
    if (action === "cancel") fireEvent.click(screen.getByRole("button", { name: "取消参考准备" }));
    else choose([new File(["new"], "new.wav")]);
    await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
    expect(screen.getByRole("button", { name: "开始准备参考" })).toBeDisabled();
    expect(screen.getByRole("status")).toHaveTextContent("正在取消"); expect(upload).toHaveBeenCalledOnce();
    terminal = true; await act(async () => { await vi.advanceTimersByTimeAsync(300); });
    expect(screen.getByRole("button", { name: "开始准备参考" })).toBeEnabled();
    expect(request.mock.calls.filter(([method]) => method === "cancel_external_reference")).toHaveLength(1);
    expect(vi.getTimerCount()).toBe(0);
  });
  it("keeps a failed cleanup barrier until explicit retry confirms the terminal job", async () => {
    vi.useFakeTimers(); const { api, request } = harness(); upload.mockResolvedValueOnce({ uploadToken: "own-token", job: { id: "own-job", state: "running" } });
    let failStatus = true;
    request.mockImplementation(async (method) => {
      if (method === "release_reference_upload") return { released: true, pending: true, jobId: "own-job" };
      if (method === "cancel_external_reference") return { id: "own-job", state: "running", cancelRequested: true };
      if (failStatus) throw new Error("status failed");
      return { id: "own-job", state: "cancelled" };
    });
    render(<ReferencePicker api={api} onActivate={vi.fn()} />); await prepare(); choose([new File(["new"], "new.wav")]);
    await act(async () => { await vi.advanceTimersByTimeAsync(1000); }); expect(screen.getByRole("alert")).toHaveTextContent("status failed");
    expect(screen.getByRole("button", { name: "开始准备参考" })).toBeDisabled();
    failStatus = false; fireEvent.click(screen.getByRole("button", { name: "重试参考清理" }));
    await act(async () => { await vi.advanceTimersByTimeAsync(300); }); expect(screen.getByRole("button", { name: "开始准备参考" })).toBeEnabled();
    expect(request.mock.calls.filter(([method]) => method === "release_reference_upload")).toHaveLength(1);
  });
  it("times out a pending cleanup status without opening the new-start barrier or leaking timers", async () => {
    vi.useFakeTimers(); const { api, request } = harness(); const status = deferred<unknown>();
    upload.mockResolvedValueOnce({ uploadToken: "own-token", job: { id: "own-job", state: "running" } });
    request.mockImplementation((method) => {
      if (method === "release_reference_upload") return Promise.resolve({ released: true, pending: true, jobId: "own-job" });
      if (method === "cancel_external_reference") return Promise.resolve({ id: "own-job", state: "running", cancelRequested: true });
      return status.promise;
    });
    render(<ReferencePicker api={api} onActivate={vi.fn()} />); await prepare(); choose([new File(["new"], "new.wav")]);
    await act(async () => { await vi.advanceTimersByTimeAsync(31000); });
    expect(screen.getByRole("alert")).toHaveTextContent(/timed out/i); expect(screen.getByRole("button", { name: "开始准备参考" })).toBeDisabled(); expect(vi.getTimerCount()).toBe(0);
    await act(async () => { status.resolve({ id: "own-job", state: "cancelled" }); });
    expect(screen.getByRole("button", { name: "开始准备参考" })).toBeDisabled();
  });
  it("does not dispatch another status RPC at or after the cleanup deadline", async () => {
    vi.useFakeTimers(); const { api, request } = harness(); const times: number[] = []; const started = Date.now();
    upload.mockResolvedValueOnce({ uploadToken: "own-token", job: { id: "own-job", state: "running" } });
    request.mockImplementation(async (method) => {
      if (method === "release_reference_upload") return { released: true, pending: true, jobId: "own-job" };
      if (method === "external_reference_status") times.push(Date.now() - started);
      return { id: "own-job", state: "running", cancelRequested: true };
    });
    render(<ReferencePicker api={api} onActivate={vi.fn()} />); await prepare(); choose();
    await act(async () => { await vi.advanceTimersByTimeAsync(31000); });
    expect(times.length).toBeGreaterThan(0); expect(times.every((time) => time < 30000)).toBe(true);
    expect(vi.getTimerCount()).toBe(0);
  });
  it("supports StrictMode replay without duplicate upload", async () => {
    const activate = vi.fn(); render(<StrictMode><ReferencePicker api={harness().api} onActivate={activate} /></StrictMode>); await prepare();
    fireEvent.click(screen.getByRole("button", { name: "搜索此参考的相似音效" })); expect(activate).toHaveBeenCalledWith(reference); expect(upload).toHaveBeenCalledOnce();
  });
});

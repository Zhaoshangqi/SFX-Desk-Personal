import { act, cleanup, createEvent, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import ReferencePicker from "./ReferencePicker";
import ReferenceAudition from "./ReferenceAudition";
import App from "./App";
import Organizer from "./Organizer";
import { selectReferenceFile, uploadReferenceFile } from "./reference-input";
import { releaseReferenceToken } from "./reference-lifetime";
import { emptyOrganization, type Collection } from "./organization-model";
import { createProject } from "./studio-model";
import type { DesktopApi } from "./lib/backend";
import type { ExternalReference, ReferenceJob, ReferencePreview } from "./contracts";
import type { ScheduledRequest } from "./lib/request-scheduling";

const reference: ExternalReference = {
  version: 1, fileName: "review.wav", sha256: "a".repeat(64), modelSha256: "b".repeat(64),
  embeddingSpaceId: "clap-lora-v3", preprocessing: "clap-lora-v3-mean-10s-hop5-ffmpeg-v1",
  durationSeconds: 1, embedding: [1, ...Array(511).fill(0)],
};
const completed: ReferenceJob = { id: "review-job", state: "completed", reference };
const preview: ReferencePreview = {
  version: 1, jobId: completed.id, sourceSha256: reference.sha256, path: "E:\\review-preview.wav",
  durationSeconds: 1, sampleRate: 48000, channels: 2, frames: 48000, peaks: [0, .5, 1],
  previewPolicy: "reference-first-stream-stereo-48000-pcm16-listening-ffmpeg-v1",
};

type ResponseOverrides = Record<string, (params: Record<string, unknown>) => unknown>;

function reviewHarness(job = completed, overrides: ResponseOverrides = {}) {
  let uploaded = { fileName: "review.wav", size: 5 };
  const source = { id: 1, libraryId: "review-library", path: "E:\\peer.wav", fileName: "peer.wav", extension: "wav", parentPath: "E:\\", sizeBytes: 5, score: .5 };
  const request = vi.fn(async (method: string, params: Record<string, unknown> = {}): Promise<unknown> => {
    if (method === "list_workspaces") return { workspaces: [], activeId: null };
    if (method === "search_result_facets") return null;
    if (overrides[method]) return overrides[method](params);
    if (method === "begin_reference_upload") {
      uploaded = { fileName: String(params.file_name), size: Number(params.size) };
      return { token: "review-token", ...uploaded, chunkBytes: 196608 };
    }
    if (method === "append_reference_upload") return { offset: Number(params.offset) + atob(String(params.data)).length };
    if (method === "seal_reference_upload") return { token: "review-token", ...uploaded, path: "E:\\review-upload.wav", sha256: reference.sha256 };
    if (["start_reference_upload", "start_external_reference", "external_reference_status"].includes(method)) return job;
    if (method === "cancel_external_reference") return { id: params.job_id, state: "cancelled" };
    if (method === "release_reference_upload") return { released: true, pending: false };
    if (method === "preview_external_reference") return { ...preview, jobId: job.id, sourceSha256: job.reference?.sha256 };
    if (method === "organization" || method === "record_interaction") return emptyOrganization;
    if (["jobs", "effect_presets"].includes(method)) return [];
    if (method === "list_projects") return [{ id: "review-project", name: "Review", revision: 1 }];
    if (method === "load_project") return { id: "review-project", revision: 1, project: createProject() };
    if (method === "save_project") return { id: "review-project", revision: 2, project: params.project };
    if (method === "health") return { files: 1, vectors: 1, freeBytes: 1000 };
    if (method === "facets") return { categories: [], history: [] };
    if (method === "search") return { sessionId: "review-parent", results: [source], total: 1, hasMore: false, warning: null, elapsedMs: 1, totalIsExact: true };
    if (method === "detail") return { ...source, tags: [] };
    if (method === "preview") return { path: "E:\\peer-preview.wav", duration: 1, peaks: [.5], fileId: 1, sourceIdentity: "review-source" };
    if (method === "render_history") return [{ id: "review-render", project_id: "review-project", state: "completed", error: null, result: { previewPath: "E:\\review-render.wav", outputs: [] } }];
    throw new Error(`Unexpected review RPC ${method}`);
  });
  const cancel = vi.fn().mockResolvedValue({ scope: "reference_preview", generation: 1, status: "requested" });
  const scheduledRequest = vi.fn((method: string, params: Record<string, unknown>, _scope: string) => Object.assign(request(method, params), { cancel }) as ScheduledRequest<unknown>);
  const toAssetUrl = vi.fn((path: string) => `asset://localhost/${path}`);
  const api = {
    request, scheduledRequest, toAssetUrl, chooseReference: vi.fn().mockResolvedValue("E:\\review.wav"),
    listLibraries: vi.fn().mockResolvedValue([]), inspectSoundSeekerIndex: vi.fn().mockResolvedValue({ detected: false, libraries: [] }),
  } as unknown as DesktopApi;
  return { api, request, scheduledRequest, cancel, toAssetUrl };
}

function deferred<Result>() {
  let resolve!: (value: Result) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<Result>((accept, fail) => { resolve = accept; reject = fail; });
  return { promise, resolve, reject };
}

function cancellationHarness() {
  const active: ReferenceJob = { id: "review-old-job", state: "running", cancelRequested: true };
  let terminal = false;
  const request = vi.fn(async (method: string, params: Record<string, unknown> = {}): Promise<unknown> => {
    if (method === "start_external_reference") return { id: active.id, state: "running" };
    if (method === "cancel_external_reference") return active;
    if (method === "external_reference_status") return terminal ? { id: active.id, state: "cancelled" } : active;
    if (method === "release_reference_upload") return { released: true, pending: false };
    throw new Error(`Unexpected review RPC ${method}: ${JSON.stringify(params)}`);
  });
  const chooseReference = vi.fn().mockResolvedValue("E:\\review-old.wav");
  const api = { request, chooseReference, toAssetUrl: (path: string) => path } as unknown as DesktopApi;
  return { api, request, active, finish: () => { terminal = true; } };
}

function openReference() {
  fireEvent.click(screen.getByRole("button", { name: "外部音频找相似" }));
}

function selectFile(file = new File(["sound"], "review-new.wav")) {
  fireEvent.change(screen.getByLabelText("参考音频文件"), { target: { files: [file] } });
}

async function startReference() {
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "开始准备参考" })); });
}

async function prepareNative() {
  openReference();
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "选择参考音频" })); });
  await startReference();
}

async function prepareAudition() {
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "准备参考试听" })); });
}

beforeEach(() => {
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue();
});

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe("independent reference cancellation boundary", () => {
  it.each(["cancel_external_reference", "external_reference_status"])("failed DOM upload cleanup retries %s and unlocks only after terminal", async (failedMethod) => {
    const start = deferred<ReferenceJob>();
    let recovered = false;
    let terminal = false;
    const active = { id: "retry-owned-job", state: "running", cancelRequested: true };
    const { api, request } = reviewHarness(completed, {
      start_reference_upload: () => start.promise,
      release_reference_upload: () => ({ released: true, pending: true, jobId: active.id }),
      cancel_external_reference: () => {
        if (failedMethod === "cancel_external_reference" && !recovered) throw new Error("temporary-cleanup-failure");
        return active;
      },
      external_reference_status: () => {
        if (failedMethod === "external_reference_status" && !recovered) throw new Error("temporary-cleanup-failure");
        return terminal ? { id: active.id, state: "cancelled" } : active;
      },
    });
    render(<ReferencePicker api={api} onActivate={vi.fn()} />);
    openReference();
    selectFile(new File(["sound"], "review.wav"));
    await startReference();
    await waitFor(() => expect(request).toHaveBeenCalledWith("start_reference_upload", { token: "review-token" }));
    fireEvent.click(screen.getByRole("button", { name: "取消参考准备" }));
    const retry = await screen.findByRole("button", { name: "重试参考清理" });
    expect(screen.getByRole("alert")).toHaveTextContent("temporary-cleanup-failure");
    expect(screen.getByRole("button", { name: "开始准备参考" })).toBeDisabled();
    const failedCalls = request.mock.calls.filter(([method]) => method === failedMethod).length;
    recovered = true;
    fireEvent.click(retry);
    await act(async () => { await new Promise<void>((resolve) => setTimeout(resolve, 300)); });
    expect.soft(request.mock.calls.filter(([method]) => method === failedMethod).length).toBeGreaterThan(failedCalls);
    expect(screen.getByRole("button", { name: "开始准备参考" })).toBeDisabled();
    expect(request.mock.calls.filter(([method]) => method === "begin_reference_upload")).toHaveLength(1);
    terminal = true;
    await act(async () => { start.resolve(completed); });
    await waitFor(() => expect(screen.getByRole("button", { name: "开始准备参考" })).toBeEnabled());
    expect(screen.queryByRole("button", { name: "搜索此参考的相似音效" })).not.toBeInTheDocument();
  });

  it.each(["cancel", "replacement"])("real upload lost-start %s waits for receipt-owned job terminal before another Start", async (disposal) => {
    const start = deferred<ReferenceJob>();
    let terminal = false;
    const active = { id: "receipt-active-job", state: "running", cancelRequested: true };
    const { api, request } = reviewHarness(completed, {
      start_reference_upload: () => start.promise,
      release_reference_upload: () => ({ released: true, pending: true, jobId: active.id }),
      cancel_external_reference: () => active,
      external_reference_status: () => terminal ? { id: active.id, state: "cancelled" } : active,
    });
    render(<ReferencePicker api={api} onActivate={vi.fn()} />);
    openReference();
    selectFile(new File(["sound"], "review.wav"));
    await startReference();
    await waitFor(() => expect(request).toHaveBeenCalledWith("start_reference_upload", { token: "review-token" }));
    if (disposal === "cancel") fireEvent.click(screen.getByRole("button", { name: "取消参考准备" }));
    else selectFile();
    await waitFor(() => expect(request).toHaveBeenCalledWith("cancel_external_reference", { job_id: active.id }));
    await act(async () => { await new Promise<void>((resolve) => setTimeout(resolve, 300)); });
    expect.soft(screen.getByRole("button", { name: "开始准备参考" })).toBeDisabled();
    if (disposal === "cancel") expect.soft(screen.queryByRole("status")).toHaveTextContent("正在取消");
    expect.soft(request).toHaveBeenCalledWith("external_reference_status", { job_id: active.id });
    await startReference();
    expect.soft(request.mock.calls.filter(([method]) => method === "begin_reference_upload")).toHaveLength(1);
    terminal = true;
    await waitFor(() => expect(screen.getByRole("button", { name: "开始准备参考" })).toBeEnabled());
    await act(async () => { start.resolve(completed); });
    expect(screen.queryByRole("button", { name: "搜索此参考的相似音效" })).not.toBeInTheDocument();
    expect(request.mock.calls.filter(([method]) => method === "release_reference_upload")).toHaveLength(1);
  });

  it("keeps cancel-requested native work cancelling and Start disabled until terminal status", async () => {
    vi.useFakeTimers();
    const { api, request, finish } = cancellationHarness();
    render(<ReferencePicker api={api} onActivate={vi.fn()} />);
    await prepareNative();
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "取消参考准备" })); });
    expect(request).toHaveBeenCalledWith("cancel_external_reference", { job_id: "review-old-job" });
    expect.soft(screen.queryByRole("status")).toHaveTextContent("正在取消");
    expect.soft(screen.getByRole("button", { name: "开始准备参考" })).toBeDisabled();
    await act(async () => { await vi.advanceTimersByTimeAsync(600); });
    expect.soft(request).toHaveBeenCalledWith("external_reference_status", { job_id: "review-old-job" });
    expect.soft(screen.getByRole("button", { name: "开始准备参考" })).toBeDisabled();
    finish();
    await act(async () => { await vi.advanceTimersByTimeAsync(600); });
    expect(screen.getByRole("button", { name: "开始准备参考" })).toBeEnabled();
    expect(screen.queryByText("正在取消")).not.toBeInTheDocument();
  });

  it.each(["pending acknowledgement", "running cancelRequested"])(
    "new File cannot start while previous native cleanup is %s",
    async (phase) => {
      vi.useFakeTimers();
      const { api, request, active, finish } = cancellationHarness();
      const cancellation = deferred<ReferenceJob>();
      const response = request.getMockImplementation()!;
      request.mockImplementation((method, params) => method === "cancel_external_reference" ? cancellation.promise : response(method, params));
      render(<ReferencePicker api={api} onActivate={vi.fn()} />);
      await prepareNative();
      selectFile();
      if (phase === "running cancelRequested") await act(async () => { cancellation.resolve(active); });
      expect(request).toHaveBeenCalledWith("cancel_external_reference", { job_id: active.id });
      expect.soft(screen.getByRole("button", { name: "开始准备参考" })).toBeDisabled();
      await startReference();
      expect.soft(request.mock.calls.filter(([method]) => method === "begin_reference_upload")).toEqual([]);
      finish();
      await act(async () => { cancellation.resolve({ id: active.id, state: "cancelled" }); await vi.advanceTimersByTimeAsync(600); });
      expect(screen.getByRole("button", { name: "开始准备参考" })).toBeEnabled();
    },
  );
});

describe("independent retained reference and stale completion boundaries", () => {
  it("keeps running preparation alive across close and publishes its completed reference on reopen", async () => {
    vi.useFakeTimers();
    const status = deferred<ReferenceJob>();
    const { api, request } = reviewHarness({ id: completed.id, state: "running" }, { external_reference_status: () => status.promise });
    const activate = vi.fn();
    render(<ReferencePicker api={api} onActivate={activate} />);
    await prepareNative();
    await act(async () => { await vi.advanceTimersByTimeAsync(300); });
    fireEvent.click(screen.getByRole("button", { name: "关闭参考窗口" }));
    await act(async () => { status.resolve(completed); });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(request.mock.calls.filter(([method]) => /cancel|release/.test(method))).toEqual([]);
    openReference();
    expect(screen.getByRole("button", { name: "搜索此参考的相似音效" })).toBeEnabled();
    expect(activate).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "搜索此参考的相似音效" }));
    expect(activate).toHaveBeenCalledExactlyOnceWith(reference);
  });

  it("retains App active reference but disposes audition and its late play when the modal closes", async () => {
    const { api, request } = reviewHarness();
    const playing = deferred<void>();
    vi.mocked(HTMLMediaElement.prototype.play).mockReturnValueOnce(playing.promise);
    render(<App api={api} />);
    await prepareNative();
    fireEvent.click(screen.getByRole("button", { name: "搜索此参考的相似音效" }));
    await waitFor(() => expect(request).toHaveBeenCalledWith("search", expect.objectContaining({ external_reference: reference })));
    await prepareAudition();
    const obsoleteAudio = screen.getByLabelText("参考音频试听");
    fireEvent.click(screen.getByRole("button", { name: "播放参考试听" }));
    fireEvent.click(screen.getByRole("button", { name: "关闭参考窗口" }));
    expect(obsoleteAudio).not.toBeInTheDocument();
    expect(screen.getByText("外部参考：review.wav")).toBeVisible();
    openReference();
    expect(screen.getByRole("button", { name: "搜索此参考的相似音效" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "准备参考试听" })).toBeEnabled();
    vi.mocked(HTMLMediaElement.prototype.pause).mockClear();
    await act(async () => { playing.resolve(); });
    expect(vi.mocked(HTMLMediaElement.prototype.pause).mock.instances).toContain(obsoleteAudio);
    expect(screen.queryByLabelText("参考音频试听")).not.toBeInTheDocument();
    expect(request.mock.calls.filter(([method]) => method === "search")).toHaveLength(1);
    expect(request.mock.calls.filter(([method]) => /cancel|release/.test(method))).toEqual([]);
  });

  it("a closed audition's late preview cannot replace a freshly reopened audition", async () => {
    const stale = deferred<unknown>();
    let previewCount = 0;
    const { api, cancel, scheduledRequest, toAssetUrl } = reviewHarness(completed, {
      preview_external_reference: () => ++previewCount === 1 ? stale.promise : preview,
    });
    render(<ReferencePicker api={api} onActivate={vi.fn()} />);
    await prepareNative();
    await prepareAudition();
    fireEvent.click(screen.getByRole("button", { name: "关闭参考窗口" }));
    openReference();
    await prepareAudition();
    await act(async () => { stale.resolve({ ...preview, path: "E:\\obsolete-preview.wav" }); });
    expect(cancel).toHaveBeenCalledOnce();
    expect(scheduledRequest).toHaveBeenCalledTimes(2);
    expect(screen.getByLabelText("参考音频试听")).toHaveAttribute("src", `asset://localhost/${preview.path}`);
    expect(toAssetUrl).not.toHaveBeenCalledWith("E:\\obsolete-preview.wav");
    expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
  });

  it.each(["replacement", "API reuse", "unmount"])("late native chooser cannot revive after %s", async (disposal) => {
    const selection = deferred<string | null>();
    const { api, request } = reviewHarness();
    api.chooseReference = vi.fn(() => selection.promise);
    const view = render(<ReferencePicker api={api} onActivate={vi.fn()} />);
    openReference();
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "选择参考音频" })); });
    if (disposal === "replacement") selectFile();
    if (disposal === "API reuse") {
      view.rerender(<ReferencePicker api={reviewHarness().api} onActivate={vi.fn()} />);
      view.rerender(<ReferencePicker api={api} onActivate={vi.fn()} />);
      openReference();
    }
    if (disposal === "unmount") view.unmount();
    await act(async () => { selection.resolve("E:\\obsolete-selection.wav"); });
    expect(screen.queryByText("obsolete-selection.wav")).not.toBeInTheDocument();
    expect(request).not.toHaveBeenCalled();
    if (disposal === "replacement") expect(screen.getByText("review-new.wav")).toBeVisible();
  });

  it.each(["replacement", "API reuse", "unmount"])("late native start cleans its old API job without revival after %s", async (disposal) => {
    const start = deferred<ReferenceJob>();
    const old = reviewHarness(completed, { start_external_reference: () => start.promise });
    const current = reviewHarness();
    const activate = vi.fn();
    const view = render(<ReferencePicker api={old.api} onActivate={activate} />);
    await prepareNative();
    if (disposal === "replacement") selectFile();
    if (disposal === "API reuse") {
      view.rerender(<ReferencePicker api={current.api} onActivate={activate} />);
      view.rerender(<ReferencePicker api={old.api} onActivate={activate} />);
      openReference();
    }
    if (disposal === "unmount") view.unmount();
    await act(async () => { start.resolve({ id: "obsolete-native-job", state: "running" }); });
    expect(old.request).toHaveBeenCalledWith("cancel_external_reference", { job_id: "obsolete-native-job" });
    expect(current.request).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "搜索此参考的相似音效" })).not.toBeInTheDocument();
    expect(activate).not.toHaveBeenCalled();
  });

  it.each(["replacement", "API reuse", "unmount"])("late real upload begin releases only its old token after %s", async (disposal) => {
    const begin = deferred<unknown>();
    const old = reviewHarness(completed, { begin_reference_upload: () => begin.promise });
    const current = reviewHarness();
    const view = render(<ReferencePicker api={old.api} onActivate={vi.fn()} />);
    openReference();
    selectFile(new File(["sound"], "review.wav"));
    await startReference();
    expect(old.request).toHaveBeenCalledWith("begin_reference_upload", { file_name: "review.wav", size: 5 });
    if (disposal === "replacement") selectFile();
    if (disposal === "API reuse") {
      view.rerender(<ReferencePicker api={current.api} onActivate={vi.fn()} />);
      view.rerender(<ReferencePicker api={old.api} onActivate={vi.fn()} />);
      openReference();
    }
    if (disposal === "unmount") view.unmount();
    await act(async () => { begin.resolve({ token: "obsolete-token", fileName: "review.wav", size: 5, chunkBytes: 196608 }); });
    expect(old.request.mock.calls).toEqual([
      ["begin_reference_upload", { file_name: "review.wav", size: 5 }],
      ["release_reference_upload", { token: "obsolete-token" }],
    ]);
    expect(current.request).not.toHaveBeenCalled();
    expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "搜索此参考的相似音效" })).not.toBeInTheDocument();
  });

  it.each(["completed", "rejected"])("obsolete status %s cannot revive reference after API replacement", async (outcome) => {
    vi.useFakeTimers();
    const status = deferred<ReferenceJob>();
    const old = reviewHarness({ id: completed.id, state: "running" }, { external_reference_status: () => status.promise });
    const current = reviewHarness();
    const view = render(<ReferencePicker api={old.api} onActivate={vi.fn()} />);
    await prepareNative();
    await act(async () => { await vi.advanceTimersByTimeAsync(300); });
    expect(old.request).toHaveBeenCalledWith("external_reference_status", { job_id: completed.id });
    view.rerender(<ReferencePicker api={current.api} onActivate={vi.fn()} />);
    openReference();
    await act(async () => {
      if (outcome === "completed") status.resolve(completed); else status.reject(new Error("obsolete-status"));
      await vi.advanceTimersByTimeAsync(600);
    });
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "搜索此参考的相似音效" })).not.toBeInTheDocument();
    expect(current.request).not.toHaveBeenCalled();
  });
});

describe("independent audition identity and ownership boundaries", () => {
  it.each(["API reuse", "job hash reuse"])("obsolete preview is discarded across %s", async (change) => {
    const pending = deferred<unknown>();
    const old = reviewHarness(completed, { preview_external_reference: () => pending.promise });
    const view = render(<ReferenceAudition api={old.api} job={completed} />);
    await prepareAudition();
    if (change === "API reuse") view.rerender(<ReferenceAudition api={reviewHarness().api} job={completed} />);
    else view.rerender(<ReferenceAudition api={old.api} job={{ ...completed, reference: { ...reference, sha256: "c".repeat(64) } }} />);
    view.rerender(<ReferenceAudition api={old.api} job={completed} />);
    await act(async () => { pending.resolve(preview); });
    expect(old.cancel).toHaveBeenCalledOnce();
    expect(old.toAssetUrl).not.toHaveBeenCalled();
    expect(screen.queryByLabelText("参考音频试听")).not.toBeInTheDocument();
  });

  it.each(["API", "job hash"])("late old play pauses only its obsolete element after %s replacement", async (change) => {
    const pending = deferred<void>();
    vi.mocked(HTMLMediaElement.prototype.play).mockReturnValueOnce(pending.promise);
    const old = reviewHarness();
    const currentJob = change === "job hash" ? { ...completed, reference: { ...reference, sha256: "c".repeat(64) } } : completed;
    const current = reviewHarness(currentJob);
    const onPreviewPlay = vi.fn();
    const view = render(<ReferenceAudition api={old.api} job={completed} onPreviewPlay={onPreviewPlay} />);
    await prepareAudition();
    const obsoleteAudio = screen.getByLabelText("参考音频试听");
    fireEvent.click(screen.getByRole("button", { name: "播放参考试听" }));
    if (change === "API") view.rerender(<ReferenceAudition api={current.api} job={completed} onPreviewPlay={onPreviewPlay} />);
    else {
      old.request.mockResolvedValue({ ...preview, sourceSha256: currentJob.reference!.sha256 });
      view.rerender(<ReferenceAudition api={old.api} job={currentJob} onPreviewPlay={onPreviewPlay} />);
    }
    await prepareAudition();
    const currentAudio = screen.getByLabelText("参考音频试听");
    expect(currentAudio).not.toBe(obsoleteAudio);
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "播放参考试听" })); });
    fireEvent.playing(currentAudio);
    expect(onPreviewPlay).toHaveBeenCalledOnce();
    vi.mocked(HTMLMediaElement.prototype.pause).mockClear();
    await act(async () => { pending.resolve(); });
    fireEvent.playing(obsoleteAudio);
    expect(vi.mocked(HTMLMediaElement.prototype.pause).mock.instances).toContain(obsoleteAudio);
    expect(vi.mocked(HTMLMediaElement.prototype.pause).mock.instances).not.toContain(currentAudio);
    expect(onPreviewPlay).toHaveBeenCalledOnce();
    expect(screen.getByRole("button", { name: "暂停参考试听" })).toBeEnabled();
  });

  it("App peers are untouched by preparation or play promise and pause only on authorized playing", async () => {
    const { api } = reviewHarness();
    render(<App api={api} />);
    fireEvent.submit(screen.getByRole("form", { name: "搜索控制" }));
    fireEvent.click(await screen.findByRole("button", { name: "选择 peer.wav" }));
    const source = await screen.findByLabelText("音频预览");
    const region = screen.getByLabelText("选区音频预览");
    fireEvent.click(screen.getByRole("button", { name: "效果与分层" }));
    const studio = await screen.findByLabelText("分层渲染试听");
    const pause = vi.mocked(HTMLMediaElement.prototype.pause);
    pause.mockClear();
    await prepareNative();
    await prepareAudition();
    const audio = screen.getByLabelText("参考音频试听");
    fireEvent.playing(audio);
    for (const peer of [source, region, studio]) expect(pause.mock.instances).not.toContain(peer);
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "播放参考试听" })); });
    fireEvent.play(audio);
    for (const peer of [source, region, studio]) expect(pause.mock.instances).not.toContain(peer);
    fireEvent.playing(audio);
    for (const peer of [source, region, studio]) expect(pause.mock.instances).toContain(peer);
    const calls = pause.mock.calls.length;
    fireEvent.playing(audio);
    expect(pause).toHaveBeenCalledTimes(calls);
  });
});

describe("independent File and preview contract boundaries", () => {
  it("uploads a valid 255-code-unit Chinese File name verbatim without reading path authority", async () => {
    const file = new File(["sound"], `${"音".repeat(251)}.wav`);
    const readPath = vi.fn(() => { throw new Error("File.path is not authority"); });
    Object.defineProperty(file, "path", { get: readPath });
    const { api, request } = reviewHarness();
    expect(new TextEncoder().encode(file.name).length).toBeGreaterThan(255);
    expect(selectReferenceFile([file])).toBe(file);
    const uploaded = await uploadReferenceFile(api, file);
    expect(uploaded).toEqual({ uploadToken: "review-token", job: completed });
    expect(request).toHaveBeenCalledWith("begin_reference_upload", { file_name: file.name, size: file.size });
    expect(readPath).not.toHaveBeenCalled();
    await releaseReferenceToken(api.request!, uploaded.uploadToken);
    expect(request).toHaveBeenLastCalledWith("release_reference_upload", { token: "review-token" });
  });

  it.each([
    { label: "multiple Files", files: [new File(["x"], "one.wav"), new File(["y"], "two.wav")] },
    { label: "a forged File-shaped path object", files: [{ name: "fake.wav", size: 5, path: "E:\\fake.wav", slice: vi.fn() } as unknown as File] },
    { label: "a native path as File name", files: [new File(["x"], "E:\\fake.wav")] },
    { label: "a URL as File name", files: [new File(["x"], "https://example.invalid/fake.wav")] },
  ])("rejects $label before any RPC", async ({ files }) => {
    const { api, request } = reviewHarness();
    render(<ReferencePicker api={api} onActivate={vi.fn()} />);
    openReference();
    fireEvent.change(screen.getByLabelText("参考音频文件"), { target: { files } });
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "开始准备参考" })).toBeDisabled();
    expect(request).not.toHaveBeenCalled();
  });

  it.each([
    { label: "one-hour extra-frame sentinel", overrides: { frames: 3600 * 48000 + 1, durationSeconds: 3600 + 1 / 48000 } },
    { label: "extra frame with clamped duration", overrides: { frames: 3600 * 48000 + 1, durationSeconds: 3600 } },
    { label: "wrong exact version", overrides: { version: 2 } },
    { label: "foreign job", overrides: { jobId: "foreign-job" } },
    { label: "foreign source SHA", overrides: { sourceSha256: "c".repeat(64) } },
  ])("rejects $label while App reference search remains available", async ({ overrides }) => {
    const longJob = { ...completed, reference: { ...reference, durationSeconds: 3600 } };
    const { api, request, toAssetUrl } = reviewHarness(longJob, {
      preview_external_reference: () => ({ ...preview, durationSeconds: 3600, frames: 3600 * 48000, ...overrides }),
    });
    render(<App api={api} />);
    await prepareNative();
    await prepareAudition();
    expect(screen.getByRole("alert")).toHaveTextContent("参考向量仍可搜索");
    expect(screen.queryByLabelText("参考音频试听")).not.toBeInTheDocument();
    expect(toAssetUrl).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "搜索此参考的相似音效" }));
    await waitFor(() => expect(request).toHaveBeenCalledWith("search", expect.objectContaining({ mode: "audio", external_reference: longJob.reference })));
    expect(request.mock.calls.filter(([method]) => method === "start_external_reference")).toHaveLength(1);
  });

  it("accepts the exact one-hour complete preview without playing automatically", async () => {
    const longJob = { ...completed, reference: { ...reference, durationSeconds: 3600 } };
    const { api } = reviewHarness(longJob, { preview_external_reference: () => ({ ...preview, durationSeconds: 3600, frames: 3600 * 48000 }) });
    render(<ReferenceAudition api={api} job={longJob} />);
    await prepareAudition();
    expect(screen.getByRole("button", { name: "播放参考试听" })).toBeEnabled();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
  });

  it("accepts released:true pending receipt and cancels only its named job", async () => {
    const { api, request } = reviewHarness(completed, { release_reference_upload: () => ({ released: true, pending: true, jobId: "receipt-own-job" }) });
    await releaseReferenceToken(api.request!, "review-token");
    expect(request.mock.calls).toEqual([
      ["release_reference_upload", { token: "review-token" }],
      ["cancel_external_reference", { job_id: "receipt-own-job" }],
    ]);
  });
});

describe("independent global File navigation and Organizer coexistence", () => {
  it("suppresses external dragover/drop only while mounted and leaves mixed custom MIME events untouched", () => {
    const { api, request } = reviewHarness();
    const view = render(<ReferencePicker api={api} onActivate={vi.fn()} />);
    const getData = vi.fn();
    for (const eventName of ["dragOver", "drop"] as const) {
      const external = createEvent[eventName](document.body, { dataTransfer: { types: ["Files"], files: [new File(["x"], "review.wav")], getData } });
      fireEvent(document.body, external);
      expect(external.defaultPrevented).toBe(true);
      for (const mime of ["application/x-sfx-collection", "application/x-sfx-playlist-item"]) {
        const internal = createEvent[eventName](document.body, { dataTransfer: { types: ["Files", mime], files: [], getData } });
        fireEvent(document.body, internal);
        expect(internal.defaultPrevented).toBe(false);
      }
    }
    expect(getData).not.toHaveBeenCalled();
    expect(request).not.toHaveBeenCalled();
    view.unmount();
    const unowned = createEvent.drop(document.body, { dataTransfer: { types: ["Files"], files: [] } });
    fireEvent(document.body, unowned);
    expect(unowned.defaultPrevented).toBe(false);
  });

  it("real Organizer collection and playlist custom MIME drops still dispatch their own mutations", async () => {
    const first: Collection = { id: "first", name: "review-first", kind: "playlist", parent_id: null, description: "", position: 0, revision: 3 };
    const second = { ...first, id: "second", name: "review-second", position: 1 };
    const source = { id: 1, libraryId: "review-library", path: "E:\\review.wav", fileName: "review.wav", parentPath: "E:\\", extension: "wav", sizeBytes: 5, score: 0 };
    const { api, request } = reviewHarness(completed, {
      playlist_items: () => ({ collection: first, items: [source, { ...source, id: 2, fileName: "second.wav" }], total: 2, hasMore: false }),
      reorder_collections: () => ({}), edit_playlist: () => ({}),
    });
    render(<>
      <ReferencePicker api={api} onActivate={vi.fn()} />
      <Organizer api={api} visible data={{ ...emptyOrganization, collections: [first, second] }} libraries={[]} selected={null} refreshVersion={0} onChanged={vi.fn().mockResolvedValue(undefined)} onSelect={vi.fn()} onSearch={vi.fn()} onStudio={vi.fn()} />
    </>);
    const collectionData = { types: ["Files", "application/x-sfx-collection"], files: [], getData: vi.fn((mime: string) => mime === "application/x-sfx-collection" ? "second" : "") };
    await act(async () => { fireEvent.drop(screen.getByRole("button", { name: "打开 review-first" }), { dataTransfer: collectionData }); });
    expect(request).toHaveBeenCalledWith("reorder_collections", { parent_id: null, ordered_ids: ["second", "first"] });
    fireEvent.click(screen.getByRole("button", { name: "打开 review-first" }));
    await screen.findByRole("button", { name: "选择 review.wav" });
    const playlistData = { types: ["Files", "application/x-sfx-playlist-item"], files: [], getData: vi.fn((mime: string) => mime === "application/x-sfx-playlist-item" ? "2" : "") };
    await act(async () => { fireEvent.drop(screen.getAllByRole("listitem")[0], { dataTransfer: playlistData }); });
    expect(request).toHaveBeenCalledWith("edit_playlist", { collection_id: "first", expected_revision: 3, move_id: 2, before_id: 1 });
    expect(request.mock.calls.filter(([method]) => method.includes("reference"))).toEqual([]);
    expect(collectionData.getData).toHaveBeenCalledExactlyOnceWith("application/x-sfx-collection");
    expect(playlistData.getData).toHaveBeenCalledExactlyOnceWith("application/x-sfx-playlist-item");
  });
});

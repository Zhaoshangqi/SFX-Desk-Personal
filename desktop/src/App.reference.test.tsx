import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import App from "./App";
import type { DesktopApi } from "./lib/backend";
import type { ScheduledRequest } from "./lib/request-scheduling";
import { emptyOrganization } from "./organization-model";
import userEvent from "@testing-library/user-event";
import { createProject } from "./studio-model";

const reference = { version: 1, fileName: "reference.wav", durationSeconds: 1, sha256: "a".repeat(64), modelSha256: "b".repeat(64), embeddingSpaceId: "clap-lora-v3", preprocessing: "clap-lora-v3-mean-10s-hop5-ffmpeg-v1", embedding: [1, ...Array(511).fill(0)] };
function harness() {
  const savedProject = { id: "project-1", revision: 1, project: createProject() };
  const source = { id: 1, libraryId: "library", path: "E:\\sound.wav", fileName: "sound.wav", extension: "wav", parentPath: "E:\\", sizeBytes: 5, score: .5 };
  const request = vi.fn(async (method: string, params: Record<string, unknown> = {}): Promise<unknown> => {
    if (method === "list_workspaces") return { workspaces: [], activeId: null };
    if (method === "search_result_facets") return null;
    if (method === "organization") return emptyOrganization;
    if (method === "list_projects") return [{ id: savedProject.id, name: savedProject.project.name, revision: savedProject.revision }];
    if (method === "load_project") return savedProject;
    if (["jobs", "effect_presets"].includes(method)) return [];
    if (method === "health") return { files: 1, vectors: 1, freeBytes: 1000 };
    if (method === "facets") return { categories: [], history: [] };
    if (method === "search") return { sessionId: "parent", results: [source], total: 1, hasMore: false, warning: null, elapsedMs: 1, totalIsExact: true };
    if (method === "detail") return { ...source, tags: [] };
    if (method === "preview" && params.phase === "region") return { previewPath: "E:\\region-preview.wav", duration: Number(params.end) - Number(params.start), fileId: 1, sourceIdentity: "source-id" };
    if (method === "preview") return { path: "E:\\source-preview.wav", duration: 1, peaks: [.5], fileId: 1, sourceIdentity: "source-id" };
    if (method === "prepare_clip") return { token: "clip-token", path: "E:\\clip.wav", previewPath: "E:\\clip-preview.wav", duration: 1, sampleRate: 48000, channels: 2 };
    if (method === "render_history") return [{ id: "render-done", project_id: savedProject.id, state: "completed", result: { previewPath: "E:\\rendered.wav", outputs: [] } }];
    if (method === "begin_reference_upload") return { token: "upload-token", fileName: "reference.wav", size: 5, chunkBytes: 196608 };
    if (method === "append_reference_upload") return { token: "upload-token", offset: Number(params.offset) + atob(String(params.data)).length };
    if (method === "seal_reference_upload") return { token: "upload-token", path: "E:\\upload.wav", fileName: "reference.wav", size: 5, sha256: reference.sha256 };
    if (method === "start_reference_upload") return { id: "reference-job", state: "completed", reference };
    if (method === "release_reference_upload") return { token: "upload-token", released: true, pending: false, jobId: "reference-job" };
    if (method === "preview_external_reference") return { version: 1, jobId: "reference-job", path: "E:\\reference-preview.wav", durationSeconds: 1, sampleRate: 48000, channels: 2, frames: 48000, peaks: [.2, .5], sourceSha256: reference.sha256, previewPolicy: "reference-first-stream-stereo-48000-pcm16-listening-ffmpeg-v1" };
    return {};
  });
  const scheduled = vi.fn((method: string, params: Record<string, unknown>, _scope: string) => Object.assign(request(method, params), { cancel: vi.fn().mockResolvedValue({ status: "requested" }) }) as ScheduledRequest<unknown>);
  const api = { request, scheduledRequest: scheduled, toAssetUrl: (path: string) => path, listLibraries: async () => [], inspectSoundSeekerIndex: async () => ({ detected: false, libraries: [] }) } as unknown as DesktopApi;
  return { api, request, scheduled };
}
async function prepareReference() {
  fireEvent.click(screen.getByRole("button", { name: "外部音频找相似" }));
  fireEvent.change(screen.getByLabelText("参考音频文件"), { target: { files: [new File(["sound"], "reference.wav")] } });
  fireEvent.click(screen.getByRole("button", { name: "开始准备参考" }));
  await screen.findByRole("button", { name: "搜索此参考的相似音效" });
}
beforeEach(() => { vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {}); vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue(); });
afterEach(() => { cleanup(); localStorage.clear(); vi.restoreAllMocks(); });

it("places the modal trigger only in the top bar and leaves results untouched until explicit activation", async () => {
  const { api, request, scheduled } = harness(); render(<App api={api} />);
  expect(within(screen.getByRole("banner", { name: "应用工具栏" })).getByRole("button", { name: "外部音频找相似" })).toBeInTheDocument();
  await prepareReference(); expect(request.mock.calls.some(([method]) => method === "search")).toBe(false);
  expect(scheduled.mock.calls.some(([method]) => method === "preview_external_reference")).toBe(false);
  fireEvent.change(screen.getByLabelText("检索策略"), { target: { value: "auto" } });
  fireEvent.click(screen.getByRole("button", { name: "搜索此参考的相似音效" }));
  await waitFor(() => expect(request).toHaveBeenCalledWith("search", expect.objectContaining({ mode: "audio", external_reference: reference, retrieval_policy: { version: 1, mode: "auto" } })));
  expect(screen.getByRole("group", { name: "结果栏 参考 · reference.wav" })).toBeVisible();
});

it("does not submit the internal-only similarity sort for a new external audio reference", async () => {
  const { api, request } = harness();
  render(<App api={api} />);
  fireEvent.submit(screen.getByRole("form", { name: "搜索控制" }));
  fireEvent.click(await screen.findByRole("button", { name: "选择 sound.wav" }));
  fireEvent.click(screen.getByRole("button", { name: "查找相似" }));
  await screen.findByRole("button", { name: "试听参考 sound.wav" });
  await prepareReference();
  fireEvent.click(screen.getByRole("button", { name: "搜索此参考的相似音效" }));
  await waitFor(() => expect(request).toHaveBeenCalledWith("search", expect.objectContaining({
    mode: "audio", sort: "relevance", external_reference: reference,
  })));
});

it("hands actual playback between reference, source, region and Studio without preparation stealing audio", async () => {
  const { api } = harness(); render(<App api={api} />);
  fireEvent.submit(screen.getByRole("form", { name: "搜索控制" }));
  fireEvent.click(await screen.findByRole("button", { name: "选择 sound.wav" }));
  const source = await screen.findByLabelText("音频预览"); const region = screen.getByLabelText("选区音频预览");
  fireEvent.click(screen.getByRole("button", { name: "效果与分层" })); const studio = await screen.findByLabelText("分层渲染试听");
  const pause = vi.mocked(HTMLMediaElement.prototype.pause); pause.mockClear();
  await prepareReference(); await act(async () => { fireEvent.click(screen.getByRole("button", { name: "准备参考试听" })); });
  expect(pause.mock.instances).not.toContain(source); expect(pause.mock.instances).not.toContain(studio);
  const audio = screen.getByLabelText("参考音频试听");
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "播放参考试听" })); });
  fireEvent.playing(audio); await waitFor(() => expect(pause.mock.instances).toContain(source)); expect(pause.mock.instances).toContain(region); expect(pause.mock.instances).toContain(studio);
  pause.mockClear(); const play = vi.mocked(HTMLMediaElement.prototype.play); play.mockClear();
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "播放" })); fireEvent.play(source); });
  expect(play.mock.instances).toContain(source);
  await waitFor(() => expect(pause.mock.instances).toContain(audio));
  expect(pause.mock.instances).toContain(region); expect(pause.mock.instances).toContain(studio); expect(pause.mock.instances).not.toContain(source);
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "播放参考试听" })); }); fireEvent.playing(audio);
  pause.mockClear(); fireEvent.play(studio); await waitFor(() => expect(pause.mock.instances).toContain(audio));
  fireEvent.change(screen.getByLabelText("选区起点（秒）"), { target: { value: "0" } }); fireEvent.change(screen.getByLabelText("选区终点（秒）"), { target: { value: ".5" } });
  await waitFor(() => expect(screen.getByRole("button", { name: "播放选区" })).toBeEnabled());
  pause.mockClear(); await act(async () => { fireEvent.click(screen.getByRole("button", { name: "播放选区" })); }); expect(pause.mock.instances).toContain(audio);
});

it.each(["[Space]", "[Space>3/]"])("Space on the focused result row pauses and resumes without reselecting or restarting (%s)", async (keysPressed) => {
  const { api } = harness(); render(<App api={api} />);
  fireEvent.submit(screen.getByRole("form", { name: "搜索控制" }));
  const row = await screen.findByRole("button", { name: "选择 sound.wav" });
  row.focus(); fireEvent.click(row);
  const source = await screen.findByLabelText("音频预览") as HTMLAudioElement;
  await waitFor(() => expect(source).toHaveAttribute("src", "E:\\source-preview.wav"));
  await act(async () => { fireEvent.canPlay(source); });
  expect(await screen.findByRole("button", { name: "暂停" })).toBeEnabled();
  source.currentTime = .375; fireEvent.timeUpdate(source);
  const click = vi.fn(); row.addEventListener("click", click);
  const play = vi.mocked(HTMLMediaElement.prototype.play); const pause = vi.mocked(HTMLMediaElement.prototype.pause);
  play.mockClear(); pause.mockClear(); expect(row).toHaveFocus();
  expect(row).toHaveClass("result-row");
  expect(row.closest('button:not(.result-row)')).toBeNull();
  expect(screen.queryByRole("dialog", { name: "外部音频参考" })).not.toBeInTheDocument();
  const keys: KeyboardEvent[] = [];
  const captureKey = (event: KeyboardEvent) => { keys.push(event); };
  window.addEventListener("keydown", captureKey);
  await userEvent.keyboard(keysPressed);
  window.removeEventListener("keydown", captureKey);
  expect(keys).toHaveLength(keysPressed === "[Space]" ? 1 : 3);
  expect(keys.every((event) => event.key === " " && event.code === "Space" && event.defaultPrevented)).toBe(true);
  expect(pause.mock.instances).toContain(source); expect(play).not.toHaveBeenCalled();
  expect(source.currentTime).toBe(.375); expect(click).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: "播放" })).toBeEnabled();
  await userEvent.keyboard("[Space]");
  expect(play.mock.instances).toEqual([source]); expect(source.currentTime).toBe(.375); expect(click).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: "暂停" })).toBeEnabled();
});

it.each([false, true])("Space on plain reference dialog content never starts underlying source (reference playing=%s)", async (referencePlaying) => {
  const { api } = harness(); render(<App api={api} />);
  fireEvent.submit(screen.getByRole("form", { name: "搜索控制" }));
  fireEvent.click(await screen.findByRole("button", { name: "选择 sound.wav" }));
  await screen.findByLabelText("音频预览");
  await prepareReference();
  if (referencePlaying) {
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "准备参考试听" })); });
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "播放参考试听" })); });
    fireEvent.playing(screen.getByLabelText("参考音频试听"));
  }
  const play = vi.mocked(HTMLMediaElement.prototype.play); const pause = vi.mocked(HTMLMediaElement.prototype.pause);
  play.mockClear(); pause.mockClear();
  fireEvent.keyDown(screen.getByRole("dialog", { name: "外部音频参考" }), { key: " ", code: "Space" });
  await act(async () => {});
  expect(play).not.toHaveBeenCalled(); expect(pause).not.toHaveBeenCalled();
});

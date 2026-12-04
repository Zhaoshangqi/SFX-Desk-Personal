import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import type { PreviewData } from "./WaveformPlayer";
import type { AudioFileRecord } from "./contracts";
import type { DesktopApi } from "./lib/backend";
import type { RequestScope } from "./lib/request-scheduling";
import { emptyOrganization } from "./organization-model";

const file = (id: number): AudioFileRecord => ({ id, libraryId: "library", path: `E:/fixture-${id}.wav`, fileName: `fixture-${id}.wav`, extension: "wav", parentPath: "E:/", sizeBytes: 12, score: .5 });
const waveform = (id = 1): PreviewData => ({ path: "", fileId: id, sourceIdentity: `source-${id}`, duration: 10, channels: 4, sampleRate: 96000, peaks: [.4, .3], channelPeaks: [[.1, 0], [0, .2], [.3, 0], [0, .4]] });
const complete = (id = 1): PreviewData => ({ ...waveform(id), path: `E:/preview-${id}.wav` });

function deferred<Value>() {
  let resolve!: (value: Value) => void;
  let reject!: (reason: Error) => void;
  const promise = new Promise<Value>((accept, fail) => { resolve = accept; reject = fail; });
  return { promise, resolve, reject };
}

function harness() {
  const wave = deferred<PreviewData>();
  const audio = deferred<PreviewData>();
  const previews: { params: Record<string, unknown>; scope: RequestScope; cancel: ReturnType<typeof vi.fn> }[] = [];
  const request = vi.fn(async (method: string, params: Record<string, unknown> = {}) => {
    if (method === "list_workspaces") return { workspaces: [], activeId: null };
    if (method === "search_result_facets") return null;
    if (method === "organization") return emptyOrganization;
    if (method === "jobs") return [];
    if (method === "health") return { files: 2, vectors: 2, freeBytes: 1000 };
    if (method === "facets") return { categories: [], history: [] };
    if (method === "detail") return file(Number(params.file_id));
    if (method === "search") return { sessionId: "fixtures", results: [file(1), file(2)], total: 2, hasMore: false, elapsedMs: 1, totalIsExact: true };
    if (method === "preview" && params.phase === "region") return { fileId: params.file_id, sourceIdentity: params.source_identity, previewPath: "E:/region-preview.wav", duration: Number(params.end) - Number(params.start) };
    if (method === "preview") return params.file_id === 2 ? complete(2) : params.source_identity ? audio.promise : wave.promise;
    if (method === "prepare_clip") return { token: "selection-token", previewPath: "E:/selected-preview.wav", duration: Number(params.end) - Number(params.start) };
    return null;
  });
  const scheduledRequest = vi.fn((method: string, params: Record<string, unknown>, scope: RequestScope) => {
    const cancel = vi.fn().mockResolvedValue({ status: "cancelled", scope, generation: previews.length + 1 });
    if (method === "preview") previews.push({ params, scope, cancel });
    return Object.assign(request(method, params), { cancel });
  });
  const toAssetUrl = vi.fn((path: string) => `asset://localhost/${path}`);
  const api = { request, scheduledRequest, toAssetUrl, listLibraries: async () => [{ id: "library", name: "Fixtures", rootPath: "E:/", fileCount: 2, failedCount: 0, status: "ready" }], inspectSoundSeekerIndex: async () => ({ detected: false, libraries: [] }) } as unknown as DesktopApi;
  return { api, wave, audio, previews, request, toAssetUrl };
}

async function selectFile(id = 1) {
  fireEvent.click(await screen.findByRole("button", { name: `选择 fixture-${id}.wav` }));
}

beforeEach(() => {
  localStorage.clear();
  vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue();
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("two-phase preview ownership", () => {
  it("keeps a waveform frame mounted through empty, loading, and ready states", async () => {
    const backend = harness();
    render(<App api={backend.api} />);
    const frame = screen.getByLabelText("声道波形滚动区域");
    await selectFile();
    expect(screen.getByLabelText("声道波形滚动区域")).toBe(frame);
    await act(async () => backend.wave.resolve(waveform()));
    expect(screen.getByLabelText("声道波形滚动区域")).toBe(frame);
    await act(async () => backend.audio.resolve(complete()));
    expect(screen.getByLabelText("声道波形滚动区域")).toBe(frame);
  });
  it.each([0, .37])("preserves preview volume %s through selecting a different material and both loading phases", async (volume) => {
    const backend = harness(); render(<App api={backend.api} />);
    await selectFile(2); await screen.findByLabelText("音量");
    fireEvent.change(screen.getByLabelText("音量"), { target: { value: String(volume) } });
    await selectFile(1); await act(async () => backend.wave.resolve(waveform()));
    expect(screen.getByLabelText("音量")).toHaveValue(String(volume));
    expect((screen.getByLabelText("音频预览") as HTMLAudioElement).volume).toBe(volume);
    await act(async () => backend.audio.resolve(complete()));
    expect((screen.getByLabelText("选区音频预览") as HTMLAudioElement).volume).toBe(volume);
    const playedVolumes: number[] = [];
    vi.mocked(HTMLMediaElement.prototype.play).mockImplementation(function (this: HTMLMediaElement) { playedVolumes.push(this.volume); return Promise.resolve(); });
    fireEvent.canPlay(screen.getByLabelText("音频预览")); await act(async () => {});
    expect(playedVolumes).toEqual([volume]);
  });

  it("shows exact multichannel waveforms before delayed audio and preserves selection without late whole-file autoplay", async () => {
    const backend = harness();
    render(<App api={backend.api} />);
    await selectFile();
    expect(screen.getByText("正在生成波形…")).toBeInTheDocument();
    expect(backend.previews[0]).toMatchObject({ params: { file_id: 1, phase: "waveform" }, scope: "preview" });
    await act(async () => backend.wave.resolve(waveform()));
    const rows = screen.getAllByRole("img", { name: /^声道 / });
    expect(rows).toHaveLength(4);
    expect(new Set(rows.map((row) => row.querySelector("path")!.getAttribute("d"))).size).toBe(4);
    expect(screen.getByText("4 CH · 96000 Hz")).toBeInTheDocument();
    expect(screen.getByText("正在准备试听音频…")).toBeInTheDocument();
    expect(backend.previews[1]).toMatchObject({ params: { file_id: 1, source_identity: "source-1" }, scope: "preview" });
    expect(backend.previews).toHaveLength(2);
    const main = screen.getByLabelText("音频预览");
    expect(main).not.toHaveAttribute("src");
    expect(backend.toAssetUrl).not.toHaveBeenCalledWith("");
    expect(screen.getByRole("button", { name: "播放" })).toBeDisabled();
    fireEvent.canPlay(main);
    expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("选区起点（秒）"), { target: { value: "2" } });
    fireEvent.change(screen.getByLabelText("选区终点（秒）"), { target: { value: "4" } });
    fireEvent.click(screen.getByRole("button", { name: "放大选区" }));
    await act(async () => backend.audio.resolve(complete()));
    expect(screen.queryByText("正在准备试听音频…")).toBeNull();
    expect(screen.getByLabelText("音频预览")).toBe(main);
    expect(main).toHaveAttribute("src", "asset://localhost/E:/preview-1.wav");
    expect(screen.getByLabelText("选区起点（秒）")).toHaveValue(2);
    expect(screen.getByLabelText("选区终点（秒）")).toHaveValue(4);
    rows.forEach((row) => {
      expect(row).toBeInTheDocument();
      expect(row.querySelector("svg")).toHaveAttribute("viewBox", "120 0 120 60");
    });
    expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
    fireEvent.canPlay(main);
    await waitFor(() => expect(screen.getByRole("button", { name: "播放选区" })).toBeEnabled());
    expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "播放" }));
    await waitFor(() => expect(HTMLMediaElement.prototype.play).toHaveBeenCalledTimes(1));
    const region = screen.getByLabelText("选区音频预览") as HTMLAudioElement;
    expect(vi.mocked(HTMLMediaElement.prototype.play).mock.instances).toEqual([region]);
    expect(region.currentTime).toBe(0);
    fireEvent.canPlay(main);
    expect(HTMLMediaElement.prototype.play).toHaveBeenCalledTimes(1);
  });

  it.each(["cache", "legacy"])("uses one request for a ready %s response", async (kind) => {
    const backend = harness();
    render(<App api={backend.api} />);
    await selectFile();
    const ready = kind === "legacy" ? { path: complete().path, peaks: [.3], duration: 10 } : complete();
    await act(async () => backend.wave.resolve(ready));
    expect(screen.getByLabelText("音频预览")).toHaveAttribute("src", "asset://localhost/E:/preview-1.wav");
    expect(backend.previews).toHaveLength(1);
    expect(screen.queryByText("正在准备试听音频…")).toBeNull();
  });

  it("detaches and pauses old audio while the new file's waveform and audio are pending", async () => {
    const backend = harness();
    render(<App api={backend.api} />);
    await selectFile(2);
    const old = await screen.findByLabelText("音频预览");
    await waitFor(() => expect(old).toHaveAttribute("src", "asset://localhost/E:/preview-2.wav"));
    fireEvent.canPlay(old);
    await act(async () => {});
    expect(vi.mocked(HTMLMediaElement.prototype.play).mock.instances).toEqual([old]);
    vi.mocked(HTMLMediaElement.prototype.pause).mockClear();
    vi.mocked(HTMLMediaElement.prototype.play).mockClear();
    await selectFile();
    expect(old).not.toBeInTheDocument();
    expect(vi.mocked(HTMLMediaElement.prototype.pause).mock.instances).toContain(old);
    expect(screen.queryByLabelText("音频预览")).toBeNull();
    await act(async () => backend.wave.resolve(waveform()));
    const current = screen.getByLabelText("音频预览");
    expect(current).not.toHaveAttribute("src");
    fireEvent.canPlay(old);
    fireEvent.canPlay(current);
    await act(async () => {});
    expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
    await act(async () => backend.audio.resolve(complete()));
    fireEvent.canPlay(current);
    await act(async () => {});
    expect(vi.mocked(HTMLMediaElement.prototype.play).mock.instances).toEqual([current]);
  });

  it.each([
    ["identity", { sourceIdentity: "changed-source" }],
    ["file", { fileId: 2 }],
    ["duration", { duration: 10.001 }],
    ["missing identity", { sourceIdentity: undefined }],
    ["missing file", { fileId: undefined }],
    ["empty audio", { path: "" }],
  ] as const)("rejects a complete response with mismatched %s without replacing the waveform", async (_name, override) => {
    const backend = harness();
    render(<App api={backend.api} />);
    await selectFile();
    await act(async () => backend.wave.resolve(waveform()));
    const row = screen.getByRole("img", { name: "声道 1" });
    await act(async () => backend.audio.resolve({ ...complete(), ...override }));
    expect(await screen.findByRole("alert")).toHaveTextContent("试听音频与波形源文件不匹配");
    expect(row).toBeInTheDocument();
    const main = screen.getByLabelText("音频预览");
    expect(main).not.toHaveAttribute("src");
    fireEvent.canPlay(main);
    expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
    expect(screen.queryByText("正在准备试听音频…")).toBeNull();
  });

  it.each([{ sourceIdentity: undefined }, { fileId: 2 }, { fileId: undefined }, { duration: NaN }])("refuses an unbound waveform phase %j", async (override) => {
    const backend = harness();
    render(<App api={backend.api} />);
    await selectFile();
    await act(async () => backend.wave.resolve({ ...waveform(), ...override }));
    expect(await screen.findByRole("alert")).toHaveTextContent("波形与当前素材不匹配");
    expect(screen.queryByLabelText("音频波形")).toBeNull();
    expect(backend.previews).toHaveLength(1);
    expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
  });

  it.each(["waveform", "audio"])("cancels the current %s request on file/API change and unmount", async (phase) => {
    for (const change of ["file", "api", "unmount"]) {
      const backend = harness();
      const app = render(<App api={backend.api} />);
      await selectFile();
      if (phase === "audio") await act(async () => backend.wave.resolve(waveform()));
      const pending = backend.previews.at(-1)!;
      if (change === "file") await selectFile(2);
      if (change === "api") app.rerender(<App api={harness().api} />);
      if (change === "unmount") app.unmount();
      expect(pending.cancel).toHaveBeenCalledTimes(1);
      await act(async () => { backend.wave.resolve(waveform()); backend.audio.resolve(complete()); });
      expect(backend.toAssetUrl).not.toHaveBeenCalledWith(complete().path);
      expect(backend.previews.filter((entry) => entry.params.file_id === 1)).toHaveLength(phase === "audio" ? 2 : 1);
      if (change === "file") {
        const main = screen.getByLabelText("音频预览");
        expect(main).toHaveAttribute("src", "asset://localhost/E:/preview-2.wav");
        fireEvent.canPlay(main);
        await act(async () => {});
        expect(vi.mocked(HTMLMediaElement.prototype.play).mock.instances).toEqual([main]);
      } else expect(screen.queryByLabelText("音频预览")).toBeNull();
      app.unmount();
      vi.mocked(HTMLMediaElement.prototype.play).mockClear();
    }
  });

  it("keeps the waveform usable after audio preparation fails", async () => {
    const backend = harness();
    render(<App api={backend.api} />);
    await selectFile();
    await act(async () => backend.wave.resolve(waveform()));
    expect(backend.previews).toHaveLength(2);
    await act(async () => backend.audio.reject(new Error("conversion failed")));
    expect(await screen.findByRole("alert")).toHaveTextContent("conversion failed");
    expect(screen.getAllByRole("img", { name: /^声道 / })).toHaveLength(4);
    expect(screen.getByRole("button", { name: "放大选区" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "播放" })).toBeDisabled();
    expect(screen.getByLabelText("音频预览")).not.toHaveAttribute("src");
  });
});

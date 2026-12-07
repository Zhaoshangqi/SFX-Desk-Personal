import { createRef, type ComponentProps } from "react";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import WaveformPlayer from "./WaveformPlayer";
import type { DesktopApi } from "./lib/backend";

const preview = { path: "E:/proxy.wav", fileId: 1, sourceIdentity: "source-1", duration: 10, peaks: [.2, .7] };
function deferred<Value>() {
  let resolve!: (value: Value) => void;
  const promise = new Promise<Value>((done) => { resolve = done; });
  return { promise, resolve };
}
function setup() {
  const requests: Array<ReturnType<typeof deferred<Record<string, unknown>>> & { cancel: ReturnType<typeof vi.fn>; params: Record<string, unknown> }> = [];
  const scheduledRequest = vi.fn((_method: string, params: Record<string, unknown>) => {
    const request = { ...deferred<Record<string, unknown>>(), cancel: vi.fn().mockResolvedValue({ status: "requested" }), params };
    requests.push(request);
    return Object.assign(request.promise, { cancel: request.cancel });
  });
  const props: ComponentProps<typeof WaveformPlayer> = {
    file: { id: 1, libraryId: "fixture", path: "E:/original.wav", fileName: "original.wav", extension: "wav", parentPath: "E:/", sizeBytes: 100, score: null },
    preview, audioRef: createRef<HTMLAudioElement>(), onPlayed: vi.fn(),
    api: { toAssetUrl: (path: string) => path, scheduledRequest, request: vi.fn(() => new Promise(() => {})), transferClip: vi.fn() } as unknown as DesktopApi,
  };
  const rendered = render(<WaveformPlayer {...props} />);
  return { ...rendered, props, scheduledRequest, requests,
    update: (changes: Partial<typeof props>) => { Object.assign(props, changes); rendered.rerender(<WaveformPlayer {...props} />); } };
}
function select(start = "2", end = "4") {
  fireEvent.change(screen.getByLabelText("选区起点（秒）"), { target: { value: start } });
  fireEvent.change(screen.getByLabelText("选区终点（秒）"), { target: { value: end } });
}
async function flush() { await act(async () => {}); }
async function space(target: Element = document.body) { fireEvent.keyDown(target, { key: " ", code: "Space" }); fireEvent.keyUp(target, { key: " ", code: "Space" }); await flush(); }
async function finish(request: ReturnType<typeof setup>["requests"][number]) {
  await act(async () => request.resolve({ previewPath: "E:/fast-region.wav", duration: Number(request.params.end) - Number(request.params.start),
    sourceIdentity: request.params.source_identity, fileId: request.params.file_id, sampleRate: 48000, channels: 2, reversed: request.params.reverse === true }));
}
beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  vi.spyOn(HTMLMediaElement.prototype, "play").mockImplementation(function (this: HTMLMediaElement) {
    Object.defineProperty(this, "paused", { configurable: true, value: false }); fireEvent.play(this); return Promise.resolve();
  });
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(function (this: HTMLMediaElement) {
    const wasPaused = this.paused; Object.defineProperty(this, "paused", { configurable: true, value: true }); if (!wasPaused) fireEvent.pause(this);
  });
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks(); });

it("starts audition preparation immediately and plays without waiting for original-quality export", async () => {
  const fixture = setup(); select(); await flush();
  expect(fixture.scheduledRequest).toHaveBeenLastCalledWith("preview", { file_id: 1, phase: "region", start: 2, end: 4, source_identity: "source-1" }, "preview", "waveform-selection");
  expect(fixture.props.api.request).not.toHaveBeenCalled();
  await space(); await finish(fixture.requests.at(-1)!);
  const region = screen.getByLabelText("选区音频预览") as HTMLAudioElement;
  expect(region.paused).toBe(false); expect(region.currentTime).toBe(0); expect(fixture.props.audioRef.current!.paused).toBe(true);
  expect(screen.getByRole("button", { name: "拖动选区到 DAW" })).toBeDisabled();
  await act(async () => { await vi.advanceTimersByTimeAsync(300); });
  expect(fixture.props.api.request).toHaveBeenCalledWith("prepare_clip", expect.objectContaining({ start: 2, end: 4 }));
  expect(region.paused).toBe(false);
  region.currentTime = .8; await space(); expect(region.paused).toBe(true);
  await space(); expect(region.currentTime).toBe(0); expect(region.paused).toBe(false);
});

it("queues Space on the focused Reverse button before the reversed preview is ready", async () => {
  const fixture = setup();
  const reverse = screen.getByRole("button", { name: "反向" });
  reverse.focus(); fireEvent.click(reverse);
  expect(fixture.scheduledRequest).toHaveBeenLastCalledWith("preview", expect.objectContaining({ start: 0, end: 10, reverse: true }), "preview", "waveform-selection");
  await space(reverse);
  expect(reverse).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByRole("status")).toHaveTextContent("正在读取选区试听");
  expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
  await finish(fixture.requests.at(-1)!);
  const region = screen.getByLabelText("选区音频预览");
  expect(vi.mocked(HTMLMediaElement.prototype.play).mock.instances).toEqual([region]);
  expect(fixture.props.api.request).not.toHaveBeenCalled();
  const waveform = screen.getByLabelText("音频波形");
  waveform.setPointerCapture = vi.fn();
  waveform.hasPointerCapture = vi.fn().mockReturnValue(false);
  fireEvent.pointerDown(waveform, { button: 0, buttons: 1, clientX: 0 });
  expect(region).toHaveAttribute("src", "E:/fast-region.wav");
  expect(fixture.requests).toHaveLength(1);
  expect(fixture.requests[0].cancel).not.toHaveBeenCalled();
});

it.each(["Space", "clear", "new selection", "stop signal", "inactive", "unmount"])("cancels queued audition on %s and ignores late preparation", async (action) => {
  const fixture = setup(); select(); await flush(); await space();
  expect(fixture.requests.length).toBeGreaterThan(0);
  const request = fixture.requests.at(-1)!;
  if (action === "Space") await space();
  if (action === "clear") fireEvent.click(screen.getByRole("button", { name: "清除选区" }));
  if (action === "new selection") select("5", "7");
  if (action === "stop signal") fixture.update({ stopSignal: 1 });
  if (action === "inactive") fixture.update({ active: false });
  if (action === "unmount") fixture.unmount();
  await finish(request);
  expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
  expect(fixture.props.onPlayed).not.toHaveBeenCalled();
});

it("cancels superseded preview requests and does not accept a wrong source response", async () => {
  const fixture = setup(); select(); await flush(); const old = fixture.requests.at(-1)!;
  select("5", "7"); await flush(); expect(old.cancel).toHaveBeenCalled();
  const current = fixture.requests.at(-1)!;
  await space(); await act(async () => current.resolve({ previewPath: "E:/wrong.wav", duration: 2, sourceIdentity: "other", fileId: 2 }));
  await finish(old);
  expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
  expect(screen.getByRole("alert")).toBeInTheDocument();
});

it("keeps fast audition stable when the durable clip finishes and stops exactly on its ended event", async () => {
  const fixture = setup(); const exported = deferred<Record<string, unknown>>();
  vi.mocked(fixture.props.api.request!).mockReturnValue(exported.promise);
  select(); await flush(); await finish(fixture.requests.at(-1)!); await space();
  const region = screen.getByLabelText("选区音频预览") as HTMLAudioElement;
  const path = region.getAttribute("src");
  await act(async () => { await vi.advanceTimersByTimeAsync(300); exported.resolve({ token: "durable", path: "E:/export.wav", previewPath: "E:/export-proxy.wav", duration: 2, sampleRate: 96000, channels: 4 }); });
  expect(region.getAttribute("src")).toBe(path); expect(region.paused).toBe(false);
  expect(screen.getByRole("button", { name: "拖动选区到 DAW" })).toBeEnabled();
  fireEvent.click(screen.getByRole("checkbox", { name: "循环选区" })); expect(region.loop).toBe(true);
  fireEvent.click(screen.getByRole("checkbox", { name: "循环选区" })); expect(region.loop).toBe(false);
  region.currentTime = 2; Object.defineProperty(region, "paused", { configurable: true, value: true }); fireEvent.ended(region);
  expect(screen.getByLabelText("播放时间")).toHaveTextContent("4.000 / 10.000 s");
  expect(screen.getByRole("button", { name: "播放" })).toBeEnabled();
  expect(fixture.props.audioRef.current!.paused).toBe(true);
});

it.each(["file", "api"])("does not revive a queued region after the %s changes", async (change) => {
  const fixture = setup(); select(); await flush(); await space(); const request = fixture.requests.at(-1)!;
  if (change === "file") fixture.update({ file: { ...fixture.props.file, id: 2 }, preview: { ...preview, fileId: 2, sourceIdentity: "new-source" } });
  else fixture.update({ api: { ...fixture.props.api } });
  await finish(request); expect(request.cancel).toHaveBeenCalled();
  expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
});

it("uses the fast route when a pending full preview arrives before region playback starts", async () => {
  const fixture = setup(); fixture.update({ preview: { ...preview, path: "" } }); select(); await flush();
  expect(fixture.scheduledRequest).not.toHaveBeenCalled();
  fixture.update({ preview }); await flush();
  expect(fixture.scheduledRequest).toHaveBeenLastCalledWith("preview", expect.objectContaining({ phase: "region", start: 2, end: 4 }), "preview", "waveform-selection");
  await space(); await finish(fixture.requests.at(-1)!);
  expect((screen.getByLabelText("选区音频预览") as HTMLAudioElement).paused).toBe(false);
});

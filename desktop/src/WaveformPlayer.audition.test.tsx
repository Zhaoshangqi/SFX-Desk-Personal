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
function setup(channels?: number) {
  const requests: Array<ReturnType<typeof deferred<Record<string, unknown>>> & { cancel: ReturnType<typeof vi.fn>; params: Record<string, unknown> }> = [];
  const scheduledRequest = vi.fn((_method: string, params: Record<string, unknown>) => {
    const request = { ...deferred<Record<string, unknown>>(), cancel: vi.fn().mockResolvedValue({ status: "requested" }), params };
    requests.push(request);
    return Object.assign(request.promise, { cancel: request.cancel });
  });
  const props: ComponentProps<typeof WaveformPlayer> = {
    file: { id: 1, libraryId: "fixture", path: "E:/original.wav", fileName: "original.wav", extension: "wav", parentPath: "E:/", sizeBytes: 100, score: null },
    preview: { ...preview, channels }, audioRef: createRef<HTMLAudioElement>(), onPlayed: vi.fn(),
    api: { toAssetUrl: (path: string) => path, scheduledRequest, request: vi.fn(() => new Promise(() => {})),
      transferClip: vi.fn().mockResolvedValue({ status: "cancelled", effect: 0 }),
      transferFiles: vi.fn().mockResolvedValue({ status: "cancelled", effect: 0 }) } as unknown as DesktopApi,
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
async function finish(request: ReturnType<typeof setup>["requests"][number], activeRanges?: number[][]) {
  await act(async () => request.resolve({ previewPath: "E:/fast-region.wav", duration: Number(request.params.end) - Number(request.params.start),
    sourceIdentity: request.params.source_identity, fileId: request.params.file_id, sampleRate: 48000, channels: 2, reversed: request.params.reverse === true,
    ...(activeRanges === undefined ? {} : { activeRanges }) }));
}
function capture(element: HTMLElement) {
  vi.stubGlobal("PointerEvent", MouseEvent);
  element.setPointerCapture = vi.fn();
  element.hasPointerCapture = vi.fn().mockReturnValue(false);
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
afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

it.each([
  ["Pitch", { pitch_semitones: 4 }, { pitchSemitones: 4, channels: 2 }],
  ["左声道", { channel: "left" }, { channel: "left", channels: 1 }],
  ["右声道", { channel: "right" }, { channel: "right", channels: 1 }],
])("renders %s when the user directly drags the unprepared button", async (effect, parameters, output) => {
  const { props } = setup(2);
  const encoded = deferred<Record<string, unknown>>();
  const direct = vi.mocked(props.api.request!).mockReturnValue(encoded.promise);
  if (effect === "Pitch") fireEvent.change(screen.getByRole("spinbutton", { name: "Pitch（半音）" }), { target: { value: "4" } });
  else fireEvent.click(screen.getByRole("button", { name: effect }));
  const handle = screen.getByRole("button", { name: "准备拖出" });
  capture(handle);
  fireEvent.pointerDown(handle, { button: 0, buttons: 1, clientX: 10 });
  fireEvent.pointerMove(handle, { buttons: 1, clientX: 18 });
  await flush();
  expect(direct).toHaveBeenCalledExactlyOnceWith("prepare_clip", { file_id: 1, start: 0, end: 10, source_identity: "source-1", ...parameters });
  expect(props.api.transferClip).not.toHaveBeenCalled();
  await act(async () => encoded.resolve({ token: "processed", path: "E:/processed.wav", duration: 10, sampleRate: 48000, ...output }));
  expect(props.api.transferClip).toHaveBeenCalledExactlyOnceWith("processed", false);
  expect(props.api.transferFiles).not.toHaveBeenCalled();
});

it.each(["release", "Escape"])("prepares a directly dragged waveform selection but never starts its transfer after %s", async (cancel) => {
  const { props } = setup(2);
  const encoded = deferred<Record<string, unknown>>();
  const direct = vi.mocked(props.api.request!).mockReturnValue(encoded.promise);
  select();
  fireEvent.click(screen.getByRole("button", { name: "左声道" }));
  const wave = screen.getByLabelText("音频波形");
  capture(wave);
  vi.spyOn(wave, "getBoundingClientRect").mockReturnValue({ left: 0, width: 100 } as DOMRect);
  fireEvent.pointerDown(wave, { button: 0, buttons: 1, clientX: 30 });
  fireEvent.pointerMove(wave, { buttons: 1, clientX: 38 });
  await flush();
  expect(direct).toHaveBeenCalledExactlyOnceWith("prepare_clip", { file_id: 1, start: 2, end: 4, source_identity: "source-1", channel: "left" });
  if (cancel === "Escape") fireEvent.keyDown(wave, { key: "Escape" });
  else fireEvent.pointerUp(wave, { clientX: 38 });
  await act(async () => encoded.resolve({ token: "left", path: "E:/left.wav", duration: 2, sampleRate: 48000, channels: 1, channel: "left" }));
  expect(props.api.transferClip).not.toHaveBeenCalled();
  fireEvent.pointerDown(wave, { button: 0, buttons: 1, clientX: 30 });
  fireEvent.pointerMove(wave, { buttons: 1, clientX: 38 });
  expect(props.api.transferClip).toHaveBeenCalledExactlyOnceWith("left", false);
  expect(direct).toHaveBeenCalledTimes(1);
  await flush();
});

it("auditions crop, reverse, pitch and solo before explicitly preparing the same transform for drag", async () => {
  const { props, requests } = setup(2);
  const direct = vi.mocked(props.api.request!);
  const exported = deferred<Record<string, unknown>>();
  direct.mockReturnValue(exported.promise);
  select();
  fireEvent.change(screen.getByRole("spinbutton", { name: "Pitch（半音）" }), { target: { value: "7" } });
  fireEvent.click(screen.getByRole("button", { name: "右声道" }));
  fireEvent.click(screen.getByRole("button", { name: "反向" }));
  expect(requests.at(-1)?.params).toMatchObject({ start: 2, end: 4, channel: "right", pitch_semitones: 7, reverse: true });
  fireEvent.click(screen.getByRole("button", { name: "有声区" }));
  const audition = requests.at(-1)!;
  expect(audition.params).toMatchObject({ active_threshold_dbfs: -50, start: 2, end: 4, pitch_semitones: 7, channel: "right", reverse: true });
  await finish(audition, [[.3, .7], [1.2, 1.8]]);
  await space();
  const region = screen.getByLabelText("选区音频预览") as HTMLAudioElement;
  expect(region.paused).toBe(false);
  await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
  expect(direct).not.toHaveBeenCalled();

  const prepare = screen.getByRole("button", { name: "准备拖出" });
  expect(prepare).toHaveAttribute("draggable", "false");
  fireEvent.dragStart(prepare);
  expect(direct).not.toHaveBeenCalled();
  fireEvent.click(prepare);
  await flush();
  expect(direct).toHaveBeenCalledExactlyOnceWith("prepare_clip", { file_id: 1, start: 2, end: 4, source_identity: "source-1", channel: "right", pitch_semitones: 7, reverse: true });
  expect(prepare).toBeEnabled();
  expect(prepare).toHaveAttribute("draggable", "false");
  expect(screen.getByRole("status")).toHaveTextContent("正在准备拖出");
  expect(screen.getByRole("button", { name: "复制反向片段" })).toBeDisabled();

  vi.stubGlobal("PointerEvent", MouseEvent);
  const waveform = screen.getByLabelText("音频波形");
  waveform.setPointerCapture = vi.fn();
  waveform.hasPointerCapture = vi.fn().mockReturnValue(false);
  fireEvent.pointerDown(waveform, { button: 0, buttons: 1, ctrlKey: true, clientX: 0 });
  await act(async () => exported.resolve({ token: "right-shifted", path: "E:/right.wav", previewPath: "E:/right-export-proxy.wav", duration: 2,
    channels: 1, sampleRate: 48000, reversed: true, channel: "right", pitchSemitones: 7 }));
  fireEvent.pointerMove(waveform, { buttons: 1, ctrlKey: true, clientX: 8 });
  expect(props.api.transferClip).not.toHaveBeenCalled();
  fireEvent.pointerUp(waveform, { clientX: 8 });
  expect(region).toHaveAttribute("src", "E:/fast-region.wav");
  expect(region.paused).toBe(false);
  expect(screen.getByRole("status")).toHaveTextContent("处理片段已就绪");

  fireEvent.change(screen.getByLabelText("有声区阈值"), { target: { value: "-40" } });
  expect(requests.at(-1)?.params.active_threshold_dbfs).toBe(-40);
  const drag = screen.getByRole("button", { name: "拖动反向片段到 DAW" });
  expect(drag).toBe(prepare);
  expect(drag).toHaveAttribute("draggable", "true");
  fireEvent.click(drag);
  expect(props.api.transferClip).not.toHaveBeenCalled();
  fireEvent.pointerDown(waveform, { button: 0, buttons: 1, ctrlKey: true, clientX: 0 });
  fireEvent.pointerMove(waveform, { buttons: 1, ctrlKey: true, clientX: 8 });
  expect(props.api.transferClip).toHaveBeenCalledExactlyOnceWith("right-shifted", false);
  expect(direct).toHaveBeenCalledTimes(1);
  expect(props.api.transferFiles).not.toHaveBeenCalled();
  await flush();
  fireEvent.click(screen.getByRole("button", { name: "重置音高" }));
  expect(screen.getByLabelText("Pitch（半音）")).toHaveValue(0);
  expect(requests.at(-1)?.params).not.toHaveProperty("pitch_semitones");
});

it.each(["Pitch", "左声道", "右声道"])("does not allocate a clip for %s settings or preview alone", async (effect) => {
  const { props, requests } = setup(2);
  const pitch = screen.getByRole("spinbutton", { name: "Pitch（半音）" });
  if (effect === "Pitch") fireEvent.change(pitch, { target: { value: "4" } });
  else fireEvent.click(screen.getByRole("button", { name: effect }));
  await finish(requests.at(-1)!);
  await space();
  expect(HTMLMediaElement.prototype.play).toHaveBeenCalled();
  await act(async () => { await vi.advanceTimersByTimeAsync(400); });
  select("3", "5");
  await act(async () => { await vi.advanceTimersByTimeAsync(400); });
  expect(props.api.request).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: "准备拖出" })).toBeEnabled();
  expect(screen.getByRole("button", { name: "复制裁剪片段" })).toBeDisabled();
  fireEvent.dragStart(screen.getByRole("button", { name: "拖动原文件到 DAW" }));
  await flush();
  expect(props.api.transferFiles).toHaveBeenCalledExactlyOnceWith([1], false);
  expect(props.api.transferClip).not.toHaveBeenCalled();
});

it("reuses pending and ready exports by exact transform even when results finish out of order", async () => {
  const { props } = setup(2);
  const first = deferred<Record<string, unknown>>(), second = deferred<Record<string, unknown>>();
  const direct = vi.mocked(props.api.request!).mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);
  const pitch = screen.getByRole("spinbutton", { name: "Pitch（半音）" });
  const setPitch = (value: string) => fireEvent.change(pitch, { target: { value } });
  setPitch("4");
  const prepare = screen.getByRole("button", { name: "准备拖出" });
  fireEvent.click(prepare); fireEvent.click(prepare);
  await flush();
  setPitch("5"); setPitch("4");
  expect(prepare).toBeEnabled();
  setPitch("6");
  fireEvent.click(screen.getByRole("button", { name: "准备拖出" }));
  const clip = { path: "E:/export.wav", duration: 10, channels: 2, sampleRate: 48000 };
  await act(async () => second.resolve({ ...clip, token: "six", pitchSemitones: 6 }));
  await act(async () => first.resolve({ ...clip, token: "four", pitchSemitones: 4 }));
  fireEvent.dragStart(screen.getByRole("button", { name: "拖动处理片段到 DAW" }));
  expect(props.api.transferClip).toHaveBeenLastCalledWith("six", false);
  await flush();
  setPitch("4");
  fireEvent.dragStart(screen.getByRole("button", { name: "拖动处理片段到 DAW" }));
  expect(props.api.transferClip).toHaveBeenLastCalledWith("four", false);
  await act(async () => { await vi.advanceTimersByTimeAsync(600); });
  expect(direct).toHaveBeenCalledTimes(2);
});

it("requires an explicit retry after rejecting a mismatched transformed clip", async () => {
  const { props } = setup(2);
  const clip = { path: "E:/export.wav", duration: 10, channels: 1, sampleRate: 48000 };
  const direct = vi.mocked(props.api.request!).mockResolvedValueOnce({ ...clip, token: "wrong", channel: "right" })
    .mockResolvedValueOnce({ ...clip, token: "left", channel: "left" });
  fireEvent.click(screen.getByRole("button", { name: "左声道" }));
  fireEvent.click(screen.getByRole("button", { name: "准备拖出" }));
  await act(async () => { await vi.advanceTimersByTimeAsync(600); });
  expect(screen.getByRole("alert")).toHaveTextContent("音高或声道不匹配");
  expect(direct).toHaveBeenCalledTimes(1);
  expect(props.api.transferClip).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "重试准备拖出" }));
  await flush();
  fireEvent.dragStart(screen.getByRole("button", { name: "拖动处理片段到 DAW" }));
  expect(props.api.transferClip).toHaveBeenCalledExactlyOnceWith("left", false);
  await flush();
});

it("keeps fast audition available without native clip transfer support", async () => {
  const fixture = setup(2);
  fixture.update({ api: { ...fixture.props.api, transferClip: undefined } });
  fireEvent.click(screen.getByRole("button", { name: "左声道" }));
  const prepare = screen.getByRole("button", { name: "准备拖出" });
  expect(prepare).toBeDisabled();
  expect(prepare).toHaveAttribute("title", "当前环境不支持原生片段传输");
  fireEvent.click(prepare);
  await finish(fixture.requests.at(-1)!);
  await space();
  expect((screen.getByLabelText("选区音频预览") as HTMLAudioElement).paused).toBe(false);
  await act(async () => { await vi.advanceTimersByTimeAsync(600); });
  expect(fixture.props.api.request).not.toHaveBeenCalled();
});

it("skips leading, interior and trailing silence without exporting a different file", async () => {
  const { props, requests } = setup(2);
  const toggle = screen.getByRole("button", { name: "有声区" });
  fireEvent.click(toggle);
  expect(toggle).toHaveAttribute("aria-pressed", "true");
  await finish(requests.at(-1)!, [[1, 2], [4, 6]]);
  const region = screen.getByLabelText("选区音频预览") as HTMLAudioElement;
  await space(toggle);
  expect(region.paused).toBe(false);
  expect(region.currentTime).toBe(1);
  expect(screen.getByLabelText("播放时间")).toHaveTextContent("1.000 / 10.000 s");
  expect(screen.getByLabelText("音频波形").querySelectorAll(".waveform-quiet-region")).toHaveLength(3);
  region.currentTime = 2.1;
  fireEvent.timeUpdate(region);
  expect(region.currentTime).toBe(4);
  region.currentTime = 6.1;
  fireEvent.timeUpdate(region);
  await flush();
  expect(region.paused).toBe(true);
  await act(async () => { await vi.advanceTimersByTimeAsync(400); });
  expect(props.api.request).not.toHaveBeenCalledWith("prepare_clip", expect.anything());
  fireEvent.click(toggle);
  await space(toggle);
  expect(props.audioRef.current?.paused).toBe(false);
});

it("does not play all-silent analysis, and validates adjustable thresholds independently", async () => {
  const { requests } = setup(1);
  expect(screen.queryByRole("button", { name: "左声道" })).not.toBeInTheDocument();
  const toggle = screen.getByRole("button", { name: "有声区" });
  fireEvent.click(toggle);
  fireEvent.change(screen.getByLabelText("有声区阈值"), { target: { value: "-40" } });
  expect(requests.at(-1)?.params.active_threshold_dbfs).toBe(-40);
  await finish(requests.at(-1)!, []);
  await space(toggle);
  expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
  expect(screen.getByRole("status")).toHaveTextContent("未检测到有声区");
});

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

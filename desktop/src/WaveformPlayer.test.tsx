import { createRef } from "react";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import WaveformPlayer from "./WaveformPlayer";
import type { DesktopApi } from "./lib/backend";

const file = { id: 1, libraryId: "library", path: "E:/audio.wav", fileName: "audio.wav", extension: "wav", parentPath: "E:/", sizeBytes: 100, score: null };
const preview = { path: "E:/preview.wav", duration: 10, peaks: [.1, .6, .4], sourceIdentity: "original-1" };

const preparedClip = { token: "ready-token", path: "E:/clips/clip.wav", previewPath: "E:/preview-clip.wav", duration: 2, sampleRate: 96000, channels: 4 };

function setup(request = vi.fn().mockResolvedValue(preparedClip)) {
  const transferClip = vi.fn().mockResolvedValue(undefined);
  const transferFiles = vi.fn().mockResolvedValue(undefined);
  const api = { request, transferClip, transferFiles, toAssetUrl: (path: string) => path } as unknown as DesktopApi;
  const audioRef = createRef<HTMLAudioElement>();
  const rendered = render(<WaveformPlayer file={file} preview={preview} api={api} audioRef={audioRef} onPlayed={() => {}} />);
  return { request, transferClip, transferFiles, audioRef, api, ...rendered };
}

function pointerSurface() {
  const waveform = screen.getByLabelText("音频波形");
  waveform.setPointerCapture = vi.fn();
  waveform.hasPointerCapture = vi.fn().mockReturnValue(true);
  waveform.releasePointerCapture = vi.fn();
  waveform.getBoundingClientRect = () => ({ left: 0, width: 100, top: 0, height: 60, right: 100, bottom: 60, x: 0, y: 0, toJSON() {} });
  return waveform;
}

function selectBounds(start = "2", end = "4") {
  fireEvent.change(screen.getByLabelText("选区起点（秒）"), { target: { value: start } });
  fireEvent.change(screen.getByLabelText("选区终点（秒）"), { target: { value: end } });
}

it.each(["stop", "unmount"])("a late region play cannot steal reference playback after %s", async (disposal) => {
  const pending = deferred<void>(); const played = vi.fn();
  vi.spyOn(HTMLMediaElement.prototype, "play").mockReturnValue(pending.promise);
  const pause = vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
  const { api, audioRef, rerender, unmount } = setup();
  rerender(<WaveformPlayer file={file} preview={preview} api={api} audioRef={audioRef} onPlayed={played} />);
  selectBounds(); await waitFor(() => expect(screen.getByRole("button", { name: "播放选区" })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: "播放选区" }));
  if (disposal === "unmount") unmount(); else rerender(<WaveformPlayer file={file} preview={preview} api={api} audioRef={audioRef} onPlayed={played} stopSignal={1} />);
  pause.mockClear(); await act(async () => { pending.resolve(); }); expect(played).not.toHaveBeenCalled(); expect(pause).toHaveBeenCalled();
  unmount();
  vi.restoreAllMocks();
});

async function preparedSelection() {
  selectBounds();
  await act(async () => { await vi.advanceTimersByTimeAsync(300); });
}

function deferred<Value>() {
  let resolve!: (value: Value) => void;
  let reject!: (reason: Error) => void;
  const promise = new Promise<Value>((resolvePromise, rejectPromise) => { resolve = resolvePromise; reject = rejectPromise; });
  return { promise, resolve, reject };
}

describe("waveform selection delivery", () => {
  beforeEach(() => {
    vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
  });
  it("selects with the pointer, resizes an edge and zooms back to the full file", async () => {
    vi.stubGlobal("PointerEvent", MouseEvent);
    const { audioRef } = setup();
    const waveform = screen.getByLabelText("音频波形");
    waveform.setPointerCapture = vi.fn();
    waveform.hasPointerCapture = vi.fn().mockReturnValue(false);
    waveform.getBoundingClientRect = () => ({ left: 0, width: 100, top: 0, height: 60, right: 100, bottom: 60, x: 0, y: 0, toJSON() {} });
    fireEvent.pointerDown(waveform, { button: 0, clientX: 20 });
    fireEvent.pointerMove(waveform, { clientX: 60, buttons: 1 });
    fireEvent.pointerUp(waveform, { clientX: 60 });
    expect(screen.getByLabelText("选区起点（秒）")).toHaveValue(2);
    expect(screen.getByLabelText("选区终点（秒）")).toHaveValue(6);
    fireEvent.pointerDown(screen.getByLabelText("拖动选区终点"), { button: 0, clientX: 60 });
    fireEvent.pointerMove(waveform, { clientX: 80, buttons: 1 });
    fireEvent.pointerUp(waveform, { clientX: 80 });
    expect(screen.getByLabelText("选区终点（秒）")).toHaveValue(8);
    await userEvent.click(screen.getByRole("button", { name: "放大选区" }));
    expect(waveform.querySelector("svg")).toHaveAttribute("viewBox", "120 0 360 60");
    const selected = waveform.querySelector("[data-clip-drag]")!;
    fireEvent.pointerDown(selected, { button: 0, clientX: 50 });
    fireEvent.pointerUp(selected, { clientX: 50 });
    expect(audioRef.current!.currentTime).toBe(5);
    await userEvent.click(screen.getByRole("button", { name: "显示全波形" }));
    expect(waveform.querySelector("svg")).toHaveAttribute("viewBox", "0 0 600 60");
    vi.unstubAllGlobals();
  });
  it("prepares original-source bounds and transfers only a published clip token", async () => {
    const { request, transferClip } = setup();
    fireEvent.change(screen.getByLabelText("选区起点（秒）"), { target: { value: "2" } });
    fireEvent.change(screen.getByLabelText("选区终点（秒）"), { target: { value: "4" } });
    await waitFor(() => expect(request).toHaveBeenCalledWith("prepare_clip", { file_id: 1, start: 2, end: 4, source_identity: "original-1" }));
    const drag = await screen.findByRole("button", { name: "拖动选区到 DAW" });
    await waitFor(() => expect(drag).toHaveAttribute("draggable", "true"));
    fireEvent.dragStart(drag);
    expect(transferClip).toHaveBeenCalledWith("ready-token", false);
    await userEvent.click(screen.getByRole("button", { name: "复制裁剪片段" }));
    expect(transferClip).toHaveBeenCalledWith("ready-token", true);
  });

  it("never drags a previous prepared range while a new selection is pending", async () => {
    const request = vi.fn().mockResolvedValueOnce({ token: "old", path: "E:/old.wav", duration: 2 }).mockImplementation(() => new Promise(() => {}));
    const { transferClip } = setup(request);
    fireEvent.change(screen.getByLabelText("选区起点（秒）"), { target: { value: "2" } });
    fireEvent.change(screen.getByLabelText("选区终点（秒）"), { target: { value: "4" } });
    await waitFor(() => expect(screen.getByRole("button", { name: "拖动选区到 DAW" })).toHaveAttribute("draggable", "true"));
    fireEvent.change(screen.getByLabelText("选区终点（秒）"), { target: { value: "5" } });
    fireEvent.dragStart(screen.getByRole("button", { name: "拖动选区到 DAW" }));
    expect(transferClip).not.toHaveBeenCalled();
  });

  it("loops inside the selection and stops at its beginning", async () => {
    setup();
    vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue();
    vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
    fireEvent.change(screen.getByLabelText("选区起点（秒）"), { target: { value: "2" } });
    fireEvent.change(screen.getByLabelText("选区终点（秒）"), { target: { value: "4" } });
    await userEvent.click(screen.getByLabelText("循环选区"));
    await waitFor(() => expect(screen.getByRole("button", { name: "播放选区" })).toBeEnabled());
    await userEvent.click(screen.getByRole("button", { name: "播放选区" }));
    const region = screen.getByLabelText("选区音频预览") as HTMLAudioElement;
    expect(region.src).toContain("preview-clip.wav");
    expect(region.loop).toBe(true);
    expect(region.currentTime).toBe(0);
    await userEvent.click(screen.getByRole("button", { name: "停止" }));
    expect(region.currentTime).toBe(0);
  });
});

describe("bounded waveform Ctrl gestures", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.stubGlobal("PointerEvent", class extends MouseEvent {
      pointerId: number;
      constructor(type: string, options: PointerEventInit = {}) { super(type, options); this.pointerId = options.pointerId ?? 1; }
    });
    vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
  });
  afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

  it("exports the ORIGINAL file only after a held Ctrl-left drag crosses 4px", async () => {
    const { transferFiles, transferClip, request, audioRef } = setup();
    const waveform = pointerSurface();
    fireEvent.pointerDown(waveform, { button: 0, buttons: 1, ctrlKey: true, clientX: 20 });
    fireEvent.pointerMove(waveform, { buttons: 1, ctrlKey: true, clientX: 23 });
    expect(transferFiles).not.toHaveBeenCalled();
    fireEvent.pointerMove(waveform, { buttons: 1, ctrlKey: true, clientX: 24 });
    expect(transferFiles).toHaveBeenCalledExactlyOnceWith([1], false);
    expect(transferClip).not.toHaveBeenCalled();
    expect(screen.getByLabelText("选区起点（秒）")).toHaveValue(0);
    expect(screen.getByLabelText("选区终点（秒）")).toHaveValue(10);
    fireEvent.pointerUp(waveform, { clientX: 24 });
    await act(async () => { await vi.advanceTimersByTimeAsync(500); });
    expect(request).not.toHaveBeenCalled();
    expect(audioRef.current!.currentTime).toBe(0);
  });

  it.each([
    ["vertical original", false, 20, 43, 20, 44],
    ["diagonal original", false, 22, 42, 23, 43],
    ["vertical selection", true, 20, 43, 20, 44],
    ["diagonal selection", true, 22, 42, 23, 43],
  ] as const)("starts a %s Ctrl transfer at 4px Euclidean distance", async (_name, selected, belowX, belowY, crossedX, crossedY) => {
    const { transferFiles, transferClip } = setup();
    if (selected) await preparedSelection();
    const waveform = pointerSurface();
    fireEvent.pointerDown(waveform, { button: 0, buttons: 1, ctrlKey: true, clientX: 20, clientY: 40 });
    fireEvent.pointerMove(waveform, { buttons: 1, ctrlKey: true, clientX: belowX, clientY: belowY });
    expect(transferFiles).not.toHaveBeenCalled();
    expect(transferClip).not.toHaveBeenCalled();
    fireEvent.pointerMove(waveform, { buttons: 1, ctrlKey: true, clientX: crossedX, clientY: crossedY });
    if (selected) {
      expect(transferClip).toHaveBeenCalledExactlyOnceWith("ready-token", false);
      expect(transferFiles).not.toHaveBeenCalled();
    } else {
      expect(transferFiles).toHaveBeenCalledExactlyOnceWith([1], false);
      expect(transferClip).not.toHaveBeenCalled();
    }
    expect(screen.getByLabelText("选区起点（秒）")).toHaveValue(selected ? 2 : 0);
    expect(screen.getByLabelText("选区终点（秒）")).toHaveValue(selected ? 4 : 10);
    fireEvent.pointerUp(waveform, { clientX: crossedX, clientY: crossedY });
    await act(async () => {});
  });

  it("keeps ordinary selection's movement threshold horizontal", async () => {
    const { transferFiles, transferClip } = setup();
    await preparedSelection();
    const waveform = pointerSurface();
    fireEvent.pointerDown(waveform, { button: 0, buttons: 1, clientX: 70, clientY: 40 });
    fireEvent.pointerMove(waveform, { buttons: 1, clientX: 70, clientY: 60 });
    fireEvent.pointerMove(waveform, { buttons: 1, clientX: 72, clientY: 60 });
    expect(screen.getByLabelText("选区起点（秒）")).toHaveValue(2);
    expect(screen.getByLabelText("选区终点（秒）")).toHaveValue(4);
    fireEvent.pointerMove(waveform, { buttons: 1, clientX: 74, clientY: 60 });
    expect(screen.getByLabelText("选区起点（秒）")).toHaveValue(7);
    expect(screen.getByLabelText("选区终点（秒）")).toHaveValue(7.4);
    fireEvent.pointerUp(waveform, { clientX: 74, clientY: 60 });
    expect(transferFiles).not.toHaveBeenCalled();
    expect(transferClip).not.toHaveBeenCalled();
  });

  it("treats Ctrl-click and non-left Ctrl movement as neither selection nor transfer", () => {
    const { transferFiles } = setup();
    const waveform = pointerSurface();
    fireEvent.pointerDown(waveform, { button: 0, buttons: 1, ctrlKey: true, clientX: 20 });
    fireEvent.pointerUp(waveform, { clientX: 22 });
    fireEvent.pointerDown(waveform, { button: 2, buttons: 2, ctrlKey: true, clientX: 20 });
    fireEvent.pointerMove(waveform, { buttons: 2, ctrlKey: true, clientX: 60 });
    expect(transferFiles).not.toHaveBeenCalled();
    expect(screen.getByLabelText("选区起点（秒）")).toHaveValue(0);
  });

  it("exports the ready selection token with Ctrl even outside its green region", async () => {
    const { transferFiles, transferClip } = setup();
    await preparedSelection();
    const waveform = pointerSurface();
    fireEvent.pointerDown(waveform, { button: 0, buttons: 1, ctrlKey: true, clientX: 70 });
    fireEvent.pointerMove(waveform, { buttons: 1, ctrlKey: true, clientX: 76 });
    expect(transferClip).toHaveBeenCalledExactlyOnceWith("ready-token", false);
    expect(transferFiles).not.toHaveBeenCalled();
    expect(screen.getByLabelText("选区起点（秒）")).toHaveValue(2);
    expect(screen.getByLabelText("选区终点（秒）")).toHaveValue(4);
  });

  it("does not re-arm a not-ready Ctrl gesture when its preparation finishes", async () => {
    const preparation = deferred<typeof preparedClip>();
    const { transferFiles, transferClip } = setup(vi.fn().mockReturnValue(preparation.promise));
    selectBounds();
    await act(async () => { await vi.advanceTimersByTimeAsync(300); });
    const waveform = pointerSurface();
    fireEvent.pointerDown(waveform, { button: 0, buttons: 1, ctrlKey: true, clientX: 70 });
    fireEvent.pointerMove(waveform, { buttons: 1, ctrlKey: true, clientX: 80 });
    expect(screen.getByLabelText("选区起点（秒）")).toHaveValue(2);
    expect(screen.getByLabelText("选区终点（秒）")).toHaveValue(4);
    await act(async () => { preparation.resolve(preparedClip); });
    fireEvent.pointerMove(waveform, { buttons: 1, ctrlKey: true, clientX: 90 });
    expect(transferClip).not.toHaveBeenCalled();
    expect(transferFiles).not.toHaveBeenCalled();
    fireEvent.pointerUp(waveform, { clientX: 90 });
    fireEvent.pointerDown(waveform, { button: 0, buttons: 1, ctrlKey: true, clientX: 70 });
    fireEvent.pointerMove(waveform, { buttons: 1, ctrlKey: true, clientX: 80 });
    expect(transferClip).toHaveBeenCalledExactlyOnceWith("ready-token", false);
  });

  it.each(["up", "cancel", "lostcapture", "blur", "released"])("invalidates an armed gesture on %s even if the button is pressed again", (ending) => {
    const { transferFiles } = setup();
    const waveform = pointerSurface();
    fireEvent.pointerDown(waveform, { button: 0, buttons: 1, ctrlKey: true, clientX: 20 });
    if (ending === "up") fireEvent.pointerUp(waveform, { clientX: 20 });
    if (ending === "cancel") fireEvent.pointerCancel(waveform);
    if (ending === "lostcapture") fireEvent.lostPointerCapture(waveform);
    if (ending === "blur") fireEvent(window, new Event("blur"));
    if (ending === "released") fireEvent.pointerMove(waveform, { buttons: 0, ctrlKey: true, clientX: 21 });
    fireEvent.pointerMove(waveform, { buttons: 1, ctrlKey: true, clientX: 60 });
    expect(transferFiles).not.toHaveBeenCalled();
    expect(screen.getByLabelText("选区起点（秒）")).toHaveValue(0);
    expect(screen.getByLabelText("选区终点（秒）")).toHaveValue(10);
  });

  it("ignores moves from a different pointer", () => {
    const { transferFiles } = setup();
    const waveform = pointerSurface();
    fireEvent.pointerDown(waveform, { pointerId: 1, button: 0, buttons: 1, ctrlKey: true, clientX: 20 });
    fireEvent.pointerMove(waveform, { pointerId: 2, buttons: 1, ctrlKey: true, clientX: 60 });
    expect(transferFiles).not.toHaveBeenCalled();
    expect(screen.getByLabelText("选区起点（秒）")).toHaveValue(0);
  });

  it("keeps blank-space selection, Alt move, and the explicit ready drag button", async () => {
    const { transferClip, transferFiles } = setup();
    await preparedSelection();
    const waveform = pointerSurface();
    fireEvent.pointerDown(waveform, { button: 0, buttons: 1, clientX: 50 });
    fireEvent.pointerMove(waveform, { buttons: 1, clientX: 60 });
    fireEvent.pointerUp(waveform, { clientX: 60 });
    expect(screen.getByLabelText("选区起点（秒）")).toHaveValue(5);
    expect(screen.getByLabelText("选区终点（秒）")).toHaveValue(6);
    fireEvent.pointerDown(waveform.querySelector("[data-clip-drag]")!, { button: 0, buttons: 1, altKey: true, clientX: 30 });
    fireEvent.pointerMove(waveform, { buttons: 1, altKey: true, clientX: 40 });
    fireEvent.pointerUp(waveform, { clientX: 40 });
    expect(screen.getByLabelText("选区起点（秒）")).toHaveValue(6);
    expect(screen.getByLabelText("选区终点（秒）")).toHaveValue(7);
    await act(async () => { await vi.advanceTimersByTimeAsync(300); });
    fireEvent.dragStart(screen.getByRole("button", { name: "拖动选区到 DAW" }));
    expect(transferClip).toHaveBeenCalledExactlyOnceWith("ready-token", false);
    expect(transferFiles).not.toHaveBeenCalled();
  });

  it.each(["resolved", "rejected"])("locks all waveform transfer entries until the native request is %s", async (completion) => {
    const native = deferred<{ status: "cancelled"; effect: number }>();
    const { transferClip, transferFiles } = setup();
    transferClip.mockReturnValueOnce(native.promise);
    await preparedSelection();
    const waveform = pointerSurface();
    const button = screen.getByRole("button", { name: "拖动选区到 DAW" });
    fireEvent.dragStart(button);
    fireEvent.dragStart(button);
    fireEvent.click(screen.getByRole("button", { name: "复制裁剪片段" }));
    fireEvent.pointerCancel(waveform);
    fireEvent.click(screen.getByRole("button", { name: "清除选区" }));
    fireEvent.pointerDown(waveform, { button: 0, buttons: 1, ctrlKey: true, clientX: 20 });
    fireEvent.pointerMove(waveform, { buttons: 1, ctrlKey: true, clientX: 60 });
    expect(transferClip).toHaveBeenCalledTimes(1);
    expect(transferFiles).not.toHaveBeenCalled();
    await act(async () => {
      if (completion === "resolved") native.resolve({ status: "cancelled", effect: 0 });
      else native.reject(new Error("native failed"));
    });
    fireEvent.pointerMove(waveform, { buttons: 1, ctrlKey: true, clientX: 70 });
    expect(transferFiles).not.toHaveBeenCalled();
    fireEvent.pointerUp(waveform, { clientX: 70 });
    fireEvent.pointerDown(waveform, { button: 0, buttons: 1, ctrlKey: true, clientX: 20 });
    fireEvent.pointerMove(waveform, { buttons: 1, ctrlKey: true, clientX: 60 });
    expect(transferFiles).toHaveBeenCalledExactlyOnceWith([1], false);
  });

  it("keeps same-key prepare failure visible until an explicit retry succeeds", async () => {
    const request = vi.fn().mockRejectedValueOnce(new Error("prepare failed")).mockResolvedValue(preparedClip);
    const { transferClip } = setup(request);
    await preparedSelection();
    expect(screen.getByRole("alert")).toHaveTextContent("prepare failed");
    fireEvent.change(screen.getByLabelText("选区起点（秒）"), { target: { value: "2.0" } });
    await act(async () => { await vi.advanceTimersByTimeAsync(600); });
    expect(screen.getByRole("alert")).toHaveTextContent("prepare failed");
    expect(request).toHaveBeenCalledTimes(1);
    fireEvent.dragStart(screen.getByRole("button", { name: "拖动选区到 DAW" }));
    expect(transferClip).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "重试准备片段" }));
    await act(async () => { await vi.advanceTimersByTimeAsync(300); });
    expect(request).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "拖动选区到 DAW" })).toBeEnabled();
  });

  it("rejects changed boundaries and out-of-order preparation during a Ctrl gesture", async () => {
    const oldPreparation = deferred<typeof preparedClip>();
    const newPreparation = deferred<typeof preparedClip>();
    const { transferClip, transferFiles } = setup(vi.fn().mockReturnValueOnce(oldPreparation.promise).mockReturnValueOnce(newPreparation.promise));
    selectBounds();
    await act(async () => { await vi.advanceTimersByTimeAsync(300); });
    selectBounds("2", "5");
    await act(async () => { await vi.advanceTimersByTimeAsync(300); });
    await act(async () => { oldPreparation.resolve({ ...preparedClip, token: "old" }); });
    const waveform = pointerSurface();
    fireEvent.pointerDown(waveform, { button: 0, buttons: 1, ctrlKey: true, clientX: 20 });
    fireEvent.pointerMove(waveform, { buttons: 1, ctrlKey: true, clientX: 60 });
    fireEvent.pointerUp(waveform, { clientX: 60 });
    expect(transferClip).not.toHaveBeenCalled();
    expect(transferFiles).not.toHaveBeenCalled();
    await act(async () => { newPreparation.resolve({ ...preparedClip, token: "new" }); });
    fireEvent.pointerDown(waveform, { button: 0, buttons: 1, ctrlKey: true, clientX: 20 });
    selectBounds("2", "6");
    fireEvent.pointerMove(waveform, { buttons: 1, ctrlKey: true, clientX: 60 });
    expect(transferClip).not.toHaveBeenCalled();
  });

  it("invalidates source changes and never uses a mismatched preview's token", async () => {
    const { api, audioRef, rerender, transferClip, transferFiles } = setup();
    await preparedSelection();
    const waveform = pointerSurface();
    fireEvent.pointerDown(waveform, { button: 0, buttons: 1, ctrlKey: true, clientX: 20 });
    rerender(<WaveformPlayer file={{ ...file, id: 2 }} preview={{ ...preview, fileId: 1 }} api={api} audioRef={audioRef} onPlayed={() => {}} />);
    fireEvent.pointerMove(waveform, { buttons: 1, ctrlKey: true, clientX: 60 });
    fireEvent.pointerDown(waveform, { button: 0, buttons: 1, ctrlKey: true, clientX: 20 });
    fireEvent.pointerMove(waveform, { buttons: 1, ctrlKey: true, clientX: 60 });
    expect(transferClip).not.toHaveBeenCalled();
    expect(transferFiles).not.toHaveBeenCalled();
  });

  it.each([
    [{ status: "cancelled", effect: 1 }, "拖放已取消", null],
    [{ status: "not_started", effect: 0 }, "拖放未启动", null],
    [{ status: "dropped", effect: 0 }, "未被目标接收", null],
    [{ status: "dropped", effect: 1 }, "目标已接受文件复制", "drag"],
    [{ status: "copied", effect: 1 }, "已复制", "copy"],
    [undefined, "无法确认传输结果", null],
  ])("reports native outcome %j truthfully and records only accepted copy", async (result, expectedMessage, action) => {
    const { transferClip, request } = setup();
    transferClip.mockResolvedValue(result);
    await preparedSelection();
    request.mockImplementation(() => new Promise(() => {}));
    if (action === "drag") fireEvent.dragStart(screen.getByRole("button", { name: "拖动选区到 DAW" }));
    else fireEvent.click(screen.getByRole("button", { name: "复制裁剪片段" }));
    await act(async () => {});
    expect(screen.getByRole("status")).toHaveTextContent(expectedMessage as string);
    expect(screen.getByRole("status")).not.toHaveTextContent(/已导入|已发送/);
    const interactions = request.mock.calls.filter(([method]) => method === "record_interaction");
    expect(interactions).toEqual(action ? [["record_interaction", { file_ids: [1], action }]] : []);
    expect(screen.getByRole("button", { name: "复制裁剪片段" })).toBeEnabled();
  });

  it("does not let a rejected history write overwrite accepted-transfer feedback", async () => {
    const { transferClip, request } = setup();
    await preparedSelection();
    transferClip.mockResolvedValue({ status: "copied", effect: 1 });
    request.mockRejectedValue(new Error("history unavailable"));
    fireEvent.click(screen.getByRole("button", { name: "复制裁剪片段" }));
    await act(async () => {});
    expect(screen.getByRole("status")).toHaveTextContent("已复制");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("does not leave a waiting-native status after the selection changes during transfer", async () => {
    const native = deferred<{ status: "cancelled"; effect: number }>();
    const { transferClip } = setup();
    await preparedSelection();
    transferClip.mockReturnValueOnce(native.promise);
    fireEvent.dragStart(screen.getByRole("button", { name: "拖动选区到 DAW" }));
    fireEvent.click(screen.getByRole("button", { name: "清除选区" }));
    const waveform = pointerSurface();
    fireEvent.pointerDown(waveform, { button: 0, buttons: 1, ctrlKey: true, clientX: 20 });
    fireEvent.pointerUp(waveform, { clientX: 20 });
    expect(screen.getByRole("status")).toHaveTextContent("正在等待原生传输结果");
    await act(async () => { native.resolve({ status: "cancelled", effect: 0 }); });
    expect(screen.getByRole("status")).not.toHaveTextContent(/正在等待|按住左键继续/);
  });

  it("clears armed-only instructions when Ctrl-click ends without a transfer", () => {
    setup();
    const waveform = pointerSurface();
    fireEvent.pointerDown(waveform, { button: 0, buttons: 1, ctrlKey: true, clientX: 20 });
    expect(screen.getByRole("status")).toHaveTextContent("按住左键继续");
    fireEvent.pointerUp(waveform, { clientX: 20 });
    expect(screen.getByRole("status")).not.toHaveTextContent("按住左键继续");
  });

  it("keeps export readiness independent of an optional audition proxy", async () => {
    const { transferClip } = setup(vi.fn().mockResolvedValue({ ...preparedClip, previewPath: undefined }));
    await preparedSelection();
    expect(screen.getByRole("button", { name: "播放选区" })).toBeDisabled();
    fireEvent.dragStart(screen.getByRole("button", { name: "拖动选区到 DAW" }));
    expect(transferClip).toHaveBeenCalledExactlyOnceWith("ready-token", false);
    await act(async () => {});
  });

  it("requires a fresh gesture after Ctrl is released before the threshold", () => {
    const { transferFiles } = setup();
    const waveform = pointerSurface();
    fireEvent.pointerDown(waveform, { button: 0, buttons: 1, ctrlKey: true, clientX: 20 });
    fireEvent.pointerMove(waveform, { buttons: 1, ctrlKey: false, clientX: 22 });
    fireEvent.pointerMove(waveform, { buttons: 1, ctrlKey: true, clientX: 60 });
    expect(transferFiles).not.toHaveBeenCalled();
  });

  it("rejects invalid boundaries rather than falling back to an original-file transfer", async () => {
    const { transferClip, transferFiles } = setup();
    await preparedSelection();
    selectBounds("8", "4");
    const waveform = pointerSurface();
    fireEvent.pointerDown(waveform, { button: 0, buttons: 1, ctrlKey: true, clientX: 20 });
    fireEvent.pointerMove(waveform, { buttons: 1, ctrlKey: true, clientX: 60 });
    expect(transferClip).not.toHaveBeenCalled();
    expect(transferFiles).not.toHaveBeenCalled();
  });

  it("ignores preparation from an old source identity even with identical file and bounds", async () => {
    const oldPreparation = deferred<typeof preparedClip>();
    const newPreparation = deferred<typeof preparedClip>();
    const request = vi.fn().mockReturnValueOnce(oldPreparation.promise).mockReturnValueOnce(newPreparation.promise);
    const { api, audioRef, rerender, transferClip } = setup(request);
    selectBounds();
    await act(async () => { await vi.advanceTimersByTimeAsync(300); });
    rerender(<WaveformPlayer file={file} preview={{ ...preview, sourceIdentity: "original-2" }} api={api} audioRef={audioRef} onPlayed={() => {}} />);
    selectBounds();
    await act(async () => { await vi.advanceTimersByTimeAsync(300); });
    await act(async () => { oldPreparation.resolve({ ...preparedClip, token: "old" }); });
    expect(screen.getByRole("button", { name: "拖动选区到 DAW" })).toBeDisabled();
    await act(async () => { newPreparation.resolve({ ...preparedClip, token: "new" }); });
    fireEvent.dragStart(screen.getByRole("button", { name: "拖动选区到 DAW" }));
    expect(transferClip).toHaveBeenCalledExactlyOnceWith("new", false);
    expect(request).toHaveBeenLastCalledWith("prepare_clip", { file_id: 1, start: 2, end: 4, source_identity: "original-2" });
    await act(async () => {});
  });

  it("does not overwrite a new source's status when an old transfer resolves", async () => {
    const native = deferred<{ status: "dropped"; effect: number }>();
    const { api, audioRef, rerender, transferClip, request } = setup();
    await preparedSelection();
    transferClip.mockReturnValueOnce(native.promise);
    fireEvent.dragStart(screen.getByRole("button", { name: "拖动选区到 DAW" }));
    rerender(<WaveformPlayer file={{ ...file, id: 2 }} preview={{ ...preview, sourceIdentity: "original-2", fileId: 2 }} api={api} audioRef={audioRef} onPlayed={() => {}} />);
    await act(async () => { native.resolve({ status: "dropped", effect: 1 }); });
    expect(screen.getByRole("status")).not.toHaveTextContent(/目标已接受|正在等待/);
    expect(request).toHaveBeenLastCalledWith("record_interaction", { file_ids: [1], action: "drag" });
  });

  it("revokes pending native intent on source change, selection change and unmount", async () => {
    const native = deferred<{ status: "not_started"; effect: number }>();
    const { api, audioRef, rerender, unmount, transferFiles } = setup();
    const cancel = vi.fn();
    transferFiles.mockReturnValueOnce(Object.assign(native.promise, { cancelBeforeStart: cancel }));
    const waveform = pointerSurface();
    fireEvent.pointerDown(waveform, { pointerId: 1, button: 0, buttons: 1, ctrlKey: true, clientX: 10, clientY: 10 });
    fireEvent.pointerMove(waveform, { pointerId: 1, buttons: 1, ctrlKey: true, clientX: 20, clientY: 10 });
    rerender(<WaveformPlayer file={{ ...file, id: 2 }} preview={{ ...preview, fileId: 2 }} api={api} audioRef={audioRef} onPlayed={() => {}} />);
    expect(cancel).toHaveBeenCalled();
    cancel.mockClear();
    selectBounds();
    expect(cancel).toHaveBeenCalled();
    cancel.mockClear();
    unmount();
    expect(cancel).toHaveBeenCalled();
    await act(async () => { native.resolve({ status: "not_started", effect: 0 }); });
  });

  it("pauses both previews only for a new stop signal and preserves selection readiness", async () => {
    const { api, audioRef, rerender, request } = setup();
    await preparedSelection();
    vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue();
    fireEvent.click(screen.getByRole("button", { name: "播放选区" }));
    await act(async () => {});
    const source = audioRef.current!;
    const region = screen.getByLabelText("选区音频预览") as HTMLAudioElement;
    const pauseSource = vi.fn();
    const pauseRegion = vi.fn();
    source.pause = pauseSource;
    region.pause = pauseRegion;
    region.currentTime = .5;
    fireEvent.timeUpdate(region);
    expect(screen.getByText("2.500 / 10.000 s")).toBeInTheDocument();
    const renderSignal = (stopSignal: number) => rerender(<WaveformPlayer file={file} preview={preview} api={api} audioRef={audioRef} onPlayed={() => {}} stopSignal={stopSignal} />);
    renderSignal(0);
    expect(pauseSource).not.toHaveBeenCalled();
    expect(pauseRegion).not.toHaveBeenCalled();
    renderSignal(1);
    expect(pauseSource).toHaveBeenCalledTimes(1);
    expect(pauseRegion).toHaveBeenCalledTimes(1);
    region.currentTime = 1;
    fireEvent.timeUpdate(region);
    expect(screen.getByText("2.500 / 10.000 s")).toBeInTheDocument();
    source.currentTime = 8;
    fireEvent.timeUpdate(source);
    expect(screen.getByText("2.500 / 10.000 s")).toBeInTheDocument();
    renderSignal(1);
    expect(pauseSource).toHaveBeenCalledTimes(1);
    expect(pauseRegion).toHaveBeenCalledTimes(1);
    renderSignal(2);
    expect(pauseSource).toHaveBeenCalledTimes(2);
    expect(pauseRegion).toHaveBeenCalledTimes(2);
    expect(screen.getByLabelText("选区起点（秒）")).toHaveValue(2);
    expect(screen.getByLabelText("选区终点（秒）")).toHaveValue(4);
    expect(screen.getByRole("button", { name: "拖动选区到 DAW" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "播放选区" })).toBeEnabled();
    expect(request).toHaveBeenCalledTimes(1);
  });

  it("does not cancel an armed Ctrl gesture when a stop signal only pauses audio", async () => {
    const { api, audioRef, rerender, transferClip } = setup();
    await preparedSelection();
    const waveform = pointerSurface();
    fireEvent.pointerDown(waveform, { button: 0, buttons: 1, ctrlKey: true, clientX: 20, clientY: 40 });
    rerender(<WaveformPlayer file={file} preview={preview} api={api} audioRef={audioRef} onPlayed={() => {}} stopSignal={1} />);
    expect(waveform.releasePointerCapture).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "拖动选区到 DAW" })).toBeEnabled();
    fireEvent.pointerMove(waveform, { buttons: 1, ctrlKey: true, clientX: 20, clientY: 44 });
    expect(transferClip).toHaveBeenCalledExactlyOnceWith("ready-token", false);
    await act(async () => {});
  });

  it("invalidates Ctrl gestures when explicitly inactive", async () => {
    const { api, audioRef, rerender, transferClip, transferFiles } = setup();
    await preparedSelection();
    const waveform = pointerSurface();
    fireEvent.pointerDown(waveform, { button: 0, buttons: 1, ctrlKey: true, clientX: 20 });
    rerender(<WaveformPlayer file={file} preview={preview} api={api} audioRef={audioRef} onPlayed={() => {}} active={false} />);
    fireEvent.pointerMove(waveform, { buttons: 1, ctrlKey: true, clientX: 60 });
    fireEvent.dragStart(screen.getByRole("button", { name: "拖动选区到 DAW" }));
    expect(transferClip).not.toHaveBeenCalled();
    expect(transferFiles).not.toHaveBeenCalled();
  });
});

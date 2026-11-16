import { createRef, StrictMode, type ComponentProps } from "react";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import WaveformPlayer from "./WaveformPlayer";
import type { DesktopApi } from "./lib/backend";

const file = { id: 1, libraryId: "library", path: "E:/synthetic.wav", fileName: "synthetic.wav", extension: "wav", parentPath: "E:/", sizeBytes: 100, score: null };
const preview = { path: "E:/proxy.wav", fileId: 1, duration: 10, peaks: [.8, .6, .4], sourceIdentity: "source-1", channels: 4, sampleRate: 96000, channelPeaks: [[.1, 0, 0], [0, .2, 0], [0, 0, .3], [.4, .1, 0]] };
const clip = { token: "clip-1", path: "E:/clip.wav", previewPath: "E:/clip-proxy.wav", duration: 2, channels: 4, sampleRate: 96000 };

function setup(overrides: Partial<ComponentProps<typeof WaveformPlayer>> = {}, strict = false) {
  const props = { file, preview, audioRef: createRef<HTMLAudioElement>(), onPlayed: vi.fn(), api: { toAssetUrl: (path: string) => path, request: vi.fn().mockResolvedValue(clip), transferClip: vi.fn().mockResolvedValue({ status: "cancelled", effect: 0 }), transferFiles: vi.fn().mockResolvedValue({ status: "cancelled", effect: 0 }) } as unknown as DesktopApi, ...overrides };
  const element = () => strict ? <StrictMode><WaveformPlayer {...props} /></StrictMode> : <WaveformPlayer {...props} />;
  const rendered = render(element());
  const update = (changes: Partial<typeof props>) => { Object.assign(props, changes); rendered.rerender(element()); };
  return { ...rendered, props, update, main: props.audioRef.current!, region: screen.getByLabelText("选区音频预览") as HTMLAudioElement };
}

async function flush() { await act(async () => {}); }
async function selection() {
  fireEvent.change(screen.getByLabelText("选区起点（秒）"), { target: { value: "2" } });
  fireEvent.change(screen.getByLabelText("选区终点（秒）"), { target: { value: "4" } });
  await act(async () => { await vi.advanceTimersByTimeAsync(300); });
}
function surface() {
  const waveform = screen.getByLabelText("音频波形");
  waveform.setPointerCapture = vi.fn(); waveform.hasPointerCapture = vi.fn().mockReturnValue(false); waveform.releasePointerCapture = vi.fn();
  waveform.getBoundingClientRect = () => ({ left: 0, width: 100, top: 0, height: 240, right: 100, bottom: 240, x: 0, y: 0, toJSON() {} });
  return waveform;
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("PointerEvent", class extends MouseEvent {
    pointerId: number;
    constructor(type: string, options: PointerEventInit = {}) { super(type, options); this.pointerId = options.pointerId ?? 1; }
  });
  vi.spyOn(HTMLMediaElement.prototype, "play").mockImplementation(function (this: HTMLMediaElement) {
    Object.defineProperty(this, "paused", { configurable: true, value: false });
    fireEvent.play(this);
    return Promise.resolve();
  });
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(function (this: HTMLMediaElement) {
    const wasPaused = this.paused;
    Object.defineProperty(this, "paused", { configurable: true, value: true });
    if (!wasPaused) fireEvent.pause(this);
  });
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

describe("source channel rows", () => {
  it.each([1, 2, 4, 8])("renders %s independent labelled rows with shared zoom", (channels) => {
    const channelPeaks = Array.from({ length: channels }, (_, index) => [(index + 1) / 10, 0]);
    setup({ preview: { ...preview, channels, channelPeaks } });
    const rows = screen.getAllByRole("img", { name: /^声道 / });
    expect(rows).toHaveLength(channels);
    expect(new Set(rows.map((row) => row.querySelector("path")!.getAttribute("d"))).size).toBe(channels);
    rows.forEach((row, index) => expect(row).toHaveAccessibleName(`声道 ${index + 1}`));
    fireEvent.change(screen.getByLabelText("选区起点（秒）"), { target: { value: "2" } });
    fireEvent.change(screen.getByLabelText("选区终点（秒）"), { target: { value: "4" } });
    fireEvent.click(screen.getByRole("button", { name: "放大选区" }));
    rows.forEach((row) => expect(row.querySelector("svg")).toHaveAttribute("viewBox", "120 0 120 60"));
    expect(screen.getByLabelText("声道波形滚动区域")).toHaveClass("waveform-channel-scroll");
  });
  it("shows legacy peaks once without inventing source channels", () => {
    setup({ preview: { path: preview.path, duration: 10, peaks: preview.peaks } });
    expect(screen.queryAllByRole("img", { name: /^声道 / })).toHaveLength(0);
    expect(screen.getByRole("img", { name: "旧版波形（声道未知）" }).querySelectorAll("path")).toHaveLength(1);
  });
  it("does not duplicate legacy peaks when channel metadata is incomplete", () => {
    setup({ preview: { ...preview, channelPeaks: [preview.peaks] } });
    expect(screen.queryAllByRole("img", { name: /^声道 / })).toHaveLength(0);
    expect(screen.getByRole("img", { name: "旧版波形（声道未知）" })).toBeInTheDocument();
  });
});

describe("compact transport and Space", () => {
  it("ignores a delayed region ended event after whole-file playback takes ownership", async () => {
    const { main, region } = setup();
    await selection();
    fireEvent.click(screen.getByRole("button", { name: "播放选区" }));
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "清除选区" }));
    fireEvent.click(screen.getByRole("button", { name: "播放" }));
    await flush();
    expect(main.paused).toBe(false);
    fireEvent.ended(region);
    expect(screen.getByRole("button", { name: "暂停" })).toBeEnabled();
    fireEvent.play(main);
    expect(main.paused).toBe(false);
    fireEvent.keyDown(window, { key: " ", code: "Space" });
    expect(main.paused).toBe(true);
  });

  it("has no native controls or second seek slider and resumes main at its position", async () => {
    const { main, region, props } = setup();
    expect(main).not.toHaveAttribute("controls");
    expect(screen.getAllByRole("slider")).toHaveLength(1);
    main.currentTime = 3.25;
    fireEvent.keyDown(document.body, { code: "Space", key: " " }); await flush();
    expect(main.paused).toBe(false); expect(region.paused).toBe(true);
    expect(screen.getByRole("button", { name: "暂停" })).toBeEnabled();
    fireEvent.keyDown(document.body, { code: "Space", key: " " });
    expect(main.paused).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "播放" })); await flush();
    expect(main.currentTime).toBe(3.25); expect(main.paused).toBe(false);
    expect(props.onPlayed).toHaveBeenCalledTimes(2);
    fireEvent.change(screen.getByRole("slider", { name: "音量" }), { target: { value: "0.3" } });
    expect(main.volume).toBe(.3); expect(region.volume).toBe(.3);
  });
  it("pauses in place and restarts the selected region on the next play without overlapping main", async () => {
    const { main, region } = setup(); await selection();
    fireEvent.click(screen.getByRole("button", { name: "播放选区" })); await flush();
    region.currentTime = .75; fireEvent.timeUpdate(region);
    fireEvent.keyDown(document.body, { code: "Space", key: " " });
    expect(region.paused).toBe(true); expect(region.currentTime).toBe(.75);
    fireEvent.keyDown(document.body, { code: "Space", key: " " }); await flush();
    expect(region.currentTime).toBe(0); expect(region.paused).toBe(false); expect(main.paused).toBe(true);
    expect(screen.getByText("2.000 / 10.000 s")).toBeInTheDocument();
  });
  it("clears selection and seeks when clicking outside its bounds", async () => {
    const { main, region } = setup(); await selection();
    fireEvent.click(screen.getByRole("button", { name: "播放选区" })); await flush();
    region.currentTime = .75; fireEvent.timeUpdate(region);
    const waveform = surface(); fireEvent.pointerDown(waveform, { button: 0, buttons: 1, clientX: 70 }); fireEvent.pointerUp(waveform, { clientX: 70 });
    expect(region.paused).toBe(true); expect(main.currentTime).toBe(7);
    expect(screen.getByRole("button", { name: "播放" })).toBeEnabled();
    vi.mocked(HTMLMediaElement.prototype.play).mockClear();
    fireEvent.keyDown(document.body, { code: "Space", key: " " }); await flush();
    expect(vi.mocked(HTMLMediaElement.prototype.play).mock.instances).toEqual([main]);
    expect(screen.queryByLabelText("拖动选区起点")).not.toBeInTheDocument();
    expect(screen.getByLabelText("选区起点（秒）")).toHaveValue(0);
    expect(screen.getByLabelText("选区终点（秒）")).toHaveValue(10);
    expect(main.currentTime).toBe(7); expect(main.paused).toBe(false); expect(region.paused).toBe(true);
  });
  it("preserves the selection for an inside click and an outside drag", async () => {
    setup(); await selection(); const waveform = surface();
    fireEvent.pointerDown(waveform, { button: 0, buttons: 1, clientX: 30 }); fireEvent.pointerUp(waveform, { clientX: 30 });
    expect(screen.getByLabelText("选区起点（秒）")).toHaveValue(2);
    expect(screen.getByLabelText("选区终点（秒）")).toHaveValue(4);
    fireEvent.pointerDown(waveform, { button: 0, buttons: 1, clientX: 70 });
    fireEvent.pointerMove(waveform, { buttons: 1, clientX: 90 }); fireEvent.pointerUp(waveform, { clientX: 90 });
    expect(screen.getByLabelText("选区起点（秒）")).toHaveValue(7);
    expect(screen.getByLabelText("选区终点（秒）")).toHaveValue(9);
  });
  it("moves keyboard focus from editing to the waveform when selecting", () => {
    setup(); const waveform = surface(); screen.getByLabelText("选区起点（秒）").focus();
    fireEvent.pointerDown(waveform, { button: 0, buttons: 1, clientX: 20 });
    fireEvent.pointerMove(waveform, { buttons: 1, clientX: 60 }); fireEvent.pointerUp(waveform, { clientX: 60 });
    expect(waveform).toHaveFocus();
  });
  it("does not mistake an out-and-back selection drag for an outside click", async () => {
    setup(); await selection(); const waveform = surface();
    fireEvent.pointerDown(waveform, { button: 0, buttons: 1, clientX: 70 });
    fireEvent.pointerMove(waveform, { buttons: 1, clientX: 90 });
    fireEvent.pointerMove(waveform, { buttons: 1, clientX: 69 }); fireEvent.pointerUp(waveform, { clientX: 69 });
    expect(screen.getByLabelText("拖动选区起点")).toBeInTheDocument();
    expect(screen.getByLabelText("选区起点（秒）")).toHaveValue(7);
    expect(screen.getByLabelText("选区终点（秒）")).toHaveValue(9);
  });
  it.each(["input", "textarea", "select", "a", "summary", "contenteditable", "role-slider", "role-textbox", "role-radio", "role-option", "role-listbox", "role-treeitem"])("does not hijack Space from %s descendants", async (kind) => {
    setup();
    const target = document.createElement(kind === "contenteditable" || kind.startsWith("role-") ? "div" : kind);
    if (kind === "contenteditable") target.setAttribute("contenteditable", "true");
    if (kind.startsWith("role-")) target.setAttribute("role", kind.slice(5));
    if (kind === "a") target.setAttribute("href", "#");
    const child = document.createElement("span"); target.append(child); document.body.append(target);
    try { fireEvent.keyDown(child, { code: "Space", key: " " }); await flush(); expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled(); } finally { target.remove(); }
  });
  it.each([{ repeat: true }, { isComposing: true }, { keyCode: 229 }, { ctrlKey: true }, { altKey: true }, { shiftKey: true }, { metaKey: true }])("ignores guarded keyboard events %j", async (options) => {
    setup(); fireEvent.keyDown(document.body, { code: "Space", key: " ", ...options }); await flush();
    expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
  });
  it.each([{ active: false }, { file: { ...file, available: false } }, { preview: { ...preview, fileId: 2 } }])("never plays unavailable, inactive or mismatched sources %j", async (options) => {
    const { main } = setup(options); fireEvent.canPlay(main);
    fireEvent.keyDown(document.body, { code: "Space", key: " " }); await flush();
    expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
  });
});

describe("audition signal ownership", () => {
  it.each([false, true])("plays a positive mount once when ready (StrictMode=%s), and only retriggers for a new signal", async (strict) => {
    const { main, props, update } = setup({ autoPlaySignal: 1 }, strict);
    expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
    fireEvent.canPlay(main); await flush(); fireEvent.canPlay(main); await flush();
    expect(HTMLMediaElement.prototype.play).toHaveBeenCalledTimes(1); expect(props.onPlayed).toHaveBeenCalledTimes(1);
    main.currentTime = 6; update({ autoPlaySignal: 1 }); await flush();
    expect(main.currentTime).toBe(6);
    update({ autoPlaySignal: 2 }); await flush();
    expect(HTMLMediaElement.prototype.play).toHaveBeenCalledTimes(2); expect(main.currentTime).toBe(0);
  });
  it("consumes pending autoplay on manual playback so readiness cannot restart it", async () => {
    const { main } = setup({ autoPlaySignal: 1 });
    fireEvent.keyDown(document.body, { code: "Space", key: " " }); await flush();
    main.currentTime = 3; fireEvent.canPlay(main); await flush();
    expect(HTMLMediaElement.prototype.play).toHaveBeenCalledTimes(1); expect(main.currentTime).toBe(3);
  });
  it.each(["stop", "inactive", "source", "zero"])("cancels pending autoplay on %s without stale readiness playback", async (kind) => {
    const { main, update } = setup({ autoPlaySignal: 1 });
    if (kind === "stop") update({ stopSignal: 1 });
    if (kind === "inactive") { update({ active: false }); update({ active: true }); }
    if (kind === "source") update({ file: { ...file, id: 2 }, preview: { ...preview, fileId: 2, path: "E:/new.wav", sourceIdentity: "source-2" } });
    if (kind === "zero") update({ autoPlaySignal: 0 });
    fireEvent.canPlay(main); fireEvent.canPlay(screen.getByLabelText("音频预览")); await flush();
    expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
  });
  it("ignores detached old-source readiness while a new audition signal waits", async () => {
    const { main, update } = setup({ autoPlaySignal: 1 });
    update({ file: { ...file, id: 2 }, preview: { ...preview, fileId: 2, path: "E:/new.wav", sourceIdentity: "source-2" }, autoPlaySignal: 2 });
    fireEvent.canPlay(main); await flush(); expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
    fireEvent.canPlay(screen.getByLabelText("音频预览")); await flush(); expect(HTMLMediaElement.prototype.play).toHaveBeenCalledTimes(1);
  });
  it.each(["stop", "source", "unmount"])("never reports a late main play after %s", async (kind) => {
    let resolve!: () => void;
    vi.mocked(HTMLMediaElement.prototype.play).mockReturnValue(new Promise<void>((done) => { resolve = done; }));
    const { main, props, update, unmount } = setup({ autoPlaySignal: 1 });
    fireEvent.canPlay(main);
    if (kind === "stop") update({ stopSignal: 1 });
    if (kind === "source") update({ preview: { ...preview, sourceIdentity: "changed", path: "E:/changed.wav" } });
    if (kind === "unmount") unmount();
    await act(async () => { resolve(); }); expect(props.onPlayed).not.toHaveBeenCalled(); expect(main.paused).toBe(true);
  });
  it("does not let an older same-source play completion pause a newer audition", async () => {
    const completions: (() => void)[] = [];
    vi.mocked(HTMLMediaElement.prototype.play).mockImplementation(() => new Promise<void>((resolve) => completions.push(resolve)));
    const { main, update, props } = setup({ autoPlaySignal: 1 });
    fireEvent.canPlay(main); update({ autoPlaySignal: 2 });
    const pause = vi.fn(); main.pause = pause;
    await act(async () => { completions[0](); });
    expect(pause).not.toHaveBeenCalled(); expect(props.onPlayed).not.toHaveBeenCalled();
    await act(async () => { completions[1](); }); expect(props.onPlayed).toHaveBeenCalledTimes(1);
  });
  it.each(["bounds", "seek"])("pauses a late region promise after %s invalidates it", async (kind) => {
    let resolve!: () => void;
    vi.mocked(HTMLMediaElement.prototype.play).mockReturnValue(new Promise<void>((done) => { resolve = done; }));
    const { region, props } = setup(); await selection();
    fireEvent.click(screen.getByRole("button", { name: "播放选区" }));
    if (kind === "bounds") fireEvent.change(screen.getByLabelText("选区终点（秒）"), { target: { value: "5" } });
    else { const waveform = surface(); fireEvent.pointerDown(waveform, { button: 0, buttons: 1, clientX: 70 }); fireEvent.pointerUp(waveform, { clientX: 70 }); }
    const pause = vi.fn(); region.pause = pause;
    await act(async () => { resolve(); });
    expect(props.onPlayed).not.toHaveBeenCalled(); expect(pause).toHaveBeenCalled();
  });
  it("rejects a late region play event after external stop", async () => {
    const { region, update } = setup(); await selection();
    fireEvent.click(screen.getByRole("button", { name: "播放选区" })); await flush(); update({ stopSignal: 1 });
    const pause = vi.fn(); region.pause = pause; fireEvent.play(region);
    expect(pause).toHaveBeenCalled();
  });
  it("rejects a stale main play event after seeking invalidates a pending request", async () => {
    let resolve!: () => void;
    vi.mocked(HTMLMediaElement.prototype.play).mockReturnValue(new Promise<void>((done) => { resolve = done; }));
    const { main } = setup({ autoPlaySignal: 1 }); fireEvent.canPlay(main);
    const waveform = surface(); fireEvent.pointerDown(waveform, { button: 0, buttons: 1, clientX: 70 }); fireEvent.pointerUp(waveform, { clientX: 70 });
    const pause = vi.fn(); main.pause = pause; fireEvent.play(main);
    expect(pause).toHaveBeenCalled(); await act(async () => { resolve(); });
  });
  it("retains volume after changing source", async () => {
    const { update } = setup();
    fireEvent.change(screen.getByRole("slider", { name: "音量" }), { target: { value: ".3" } });
    update({ preview: { ...preview, sourceIdentity: "new", path: "E:/new.wav" } });
    fireEvent.keyDown(document.body, { code: "Space", key: " " }); await flush();
    expect((screen.getByLabelText("音频预览") as HTMLAudioElement).volume).toBe(.3);
  });
});

describe("waveform-only audition", () => {
  it.each([false, true])("preserves a waveform-only selection and does not revive autoplay after range edits (StrictMode=%s)", async (strict) => {
    const { main, update, props } = setup({ preview: { ...preview, path: "" }, autoPlaySignal: 1 }, strict);
    expect(main).not.toHaveAttribute("src");
    expect(screen.getByRole("button", { name: "播放" })).toBeDisabled();
    fireEvent.canPlay(main); await flush();
    expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
    await selection();
    expect(screen.getByRole("button", { name: "播放选区" })).toBeEnabled();
    fireEvent.click(screen.getByRole("button", { name: "放大选区" }));
    update({ preview }); await flush();
    expect(screen.getByLabelText("音频预览")).toBe(main);
    expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
    expect(screen.getByLabelText("选区起点（秒）")).toHaveValue(2);
    expect(screen.getByLabelText("选区终点（秒）")).toHaveValue(4);
    screen.getAllByRole("img", { name: /^声道 / }).forEach((row) => expect(row.querySelector("svg")).toHaveAttribute("viewBox", "120 0 120 60"));
    fireEvent.canPlay(main); await flush();
    expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "播放选区" })); await flush();
    expect(HTMLMediaElement.prototype.play).toHaveBeenCalledTimes(1);
    expect(props.onPlayed).toHaveBeenCalledTimes(1);
    expect(props.api.request).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: "播放选区" })).toBeEnabled();
  });
  it.each(["stop", "stop-signal", "space", "api", "inactive", "zero", "unmount"])("cancels the pending waveform audition on %s", async (kind) => {
    const { main, update, props, unmount } = setup({ preview: { ...preview, path: "" }, autoPlaySignal: 1 });
    if (kind === "stop") fireEvent.click(screen.getByRole("button", { name: "停止" }));
    if (kind === "stop-signal") update({ stopSignal: 1 });
    if (kind === "space") fireEvent.keyDown(document.body, { code: "Space", key: " " });
    if (kind === "api") update({ api: { ...props.api } });
    if (kind === "inactive") { update({ active: false }); update({ active: true }); }
    if (kind === "zero") update({ autoPlaySignal: 0 });
    if (kind === "unmount") unmount();
    expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
    if (kind !== "unmount") update({ preview });
    fireEvent.canPlay(main); await flush();
    expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
    expect(props.onPlayed).not.toHaveBeenCalled();
  });
  it("keeps only a new source's audition when readiness from the old waveform arrives", async () => {
    const { main, update } = setup({ preview: { ...preview, path: "" }, autoPlaySignal: 1 });
    const next = { ...preview, sourceIdentity: "source-2", fileId: 2, path: "E:/next.wav" };
    update({ file: { ...file, id: 2, path: "E:/next-source.wav" }, preview: { ...next, path: "" }, autoPlaySignal: 2 });
    fireEvent.canPlay(main); await flush();
    expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
    update({ preview: next });
    const current = screen.getByLabelText("音频预览");
    fireEvent.canPlay(current); await flush();
    expect(vi.mocked(HTMLMediaElement.prototype.play).mock.instances).toEqual([current]);
  });
});

describe("ordinary region delivery", () => {
  it.each([[34, 0], [30, 4], [33, 3]])("transfers ready selection at the 4px two-axis threshold %j/%j without Ctrl", async (clientX, clientY) => {
    const { props } = setup(); await selection(); const waveform = surface();
    fireEvent.pointerDown(waveform.querySelector("[data-clip-drag]")!, { button: 0, buttons: 1, clientX: 30, clientY: 0 });
    fireEvent.pointerMove(waveform, { buttons: 1, clientX: 32, clientY: 0 }); expect(props.api.transferClip).not.toHaveBeenCalled();
    fireEvent.pointerMove(waveform, { buttons: 1, clientX, clientY });
    expect(props.api.transferClip).toHaveBeenCalledExactlyOnceWith("clip-1", false);
    expect(props.api.transferFiles).not.toHaveBeenCalled(); expect(screen.getByLabelText("选区起点（秒）")).toHaveValue(2);
    await flush();
  });
  it.each(["up", "cancel", "capture", "blur", "release", "source", "selection", "inactive"])("cancels an ordinary armed transfer on %s", async (kind) => {
    const { props, update } = setup(); await selection(); const waveform = surface();
    fireEvent.pointerDown(waveform, { button: 0, buttons: 1, clientX: 30 });
    if (kind === "up") fireEvent.pointerUp(waveform, { clientX: 30 });
    if (kind === "cancel") fireEvent.pointerCancel(waveform);
    if (kind === "capture") fireEvent.lostPointerCapture(waveform);
    if (kind === "blur") fireEvent(window, new Event("blur"));
    if (kind === "release") fireEvent.pointerMove(waveform, { buttons: 0, clientX: 31 });
    if (kind === "source") update({ preview: { ...preview, sourceIdentity: "changed" } });
    if (kind === "selection") fireEvent.change(screen.getByLabelText("选区终点（秒）"), { target: { value: "5" } });
    if (kind === "inactive") update({ active: false });
    fireEvent.pointerMove(waveform, { buttons: 1, clientX: 39 }); await flush();
    expect(props.api.transferClip).not.toHaveBeenCalled(); expect(props.api.transferFiles).not.toHaveBeenCalled();
  });
  it("does not arm a pending region retrospectively when preparation completes", async () => {
    const { props } = setup();
    fireEvent.change(screen.getByLabelText("选区起点（秒）"), { target: { value: "2" } });
    fireEvent.change(screen.getByLabelText("选区终点（秒）"), { target: { value: "4" } });
    const waveform = surface(); fireEvent.pointerDown(waveform, { button: 0, buttons: 1, clientX: 30 });
    await act(async () => { await vi.advanceTimersByTimeAsync(300); });
    fireEvent.pointerMove(waveform, { buttons: 1, clientX: 39 }); await flush();
    expect(props.api.transferClip).not.toHaveBeenCalled(); expect(screen.getByLabelText("选区起点（秒）")).toHaveValue(2);
  });
  it("has a dedicated whole-file drag affordance even with a selection and no Ctrl", async () => {
    const { props } = setup(); await selection();
    const button = screen.getByRole("button", { name: "拖动原文件到 DAW" });
    fireEvent.click(button); expect(props.api.transferFiles).not.toHaveBeenCalled();
    fireEvent.dragStart(button); await flush();
    expect(props.api.transferFiles).toHaveBeenCalledExactlyOnceWith([1], false); expect(props.api.transferClip).not.toHaveBeenCalled();
  });
  it("locks both new transfer entries and revokes pending whole-file intent on source change", async () => {
    const cancelBeforeStart = vi.fn();
    let resolve!: (value: { status: "cancelled"; effect: number }) => void;
    const { props, update } = setup(); await selection();
    vi.mocked(props.api.transferFiles!).mockReturnValueOnce(Object.assign(new Promise<{ status: "cancelled"; effect: number }>((done) => { resolve = done; }), { cancelBeforeStart }));
    fireEvent.dragStart(screen.getByRole("button", { name: "拖动原文件到 DAW" }));
    fireEvent.dragStart(screen.getByRole("button", { name: "拖动原文件到 DAW" }));
    const waveform = surface(); fireEvent.pointerDown(waveform, { button: 0, buttons: 1, clientX: 30 }); fireEvent.pointerMove(waveform, { buttons: 1, clientX: 39 });
    expect(props.api.transferClip).not.toHaveBeenCalled(); expect(props.api.transferFiles).toHaveBeenCalledTimes(1);
    update({ preview: { ...preview, sourceIdentity: "new" } }); expect(cancelBeforeStart).toHaveBeenCalled();
    await act(async () => { resolve({ status: "cancelled", effect: 0 }); });
    expect(screen.getByRole("status")).not.toHaveTextContent("拖放已取消");
  });
  it("still edits handles and Alt-moves prepared ranges without transferring", async () => {
    const { props } = setup(); await selection(); const waveform = surface();
    fireEvent.pointerDown(screen.getByLabelText("拖动选区终点"), { button: 0, buttons: 1, clientX: 40 });
    fireEvent.pointerMove(waveform, { buttons: 1, clientX: 50 }); fireEvent.pointerUp(waveform, { clientX: 50 });
    expect(screen.getByLabelText("选区终点（秒）")).toHaveValue(5);
    fireEvent.pointerDown(waveform, { button: 0, buttons: 1, altKey: true, clientX: 30 });
    fireEvent.pointerMove(waveform, { buttons: 1, altKey: true, clientX: 40 }); fireEvent.pointerUp(waveform, { clientX: 40 });
    expect(screen.getByLabelText("选区起点（秒）")).toHaveValue(3); expect(screen.getByLabelText("选区终点（秒）")).toHaveValue(6);
    expect(props.api.transferClip).not.toHaveBeenCalled();
  });
});

import { createRef, type ComponentProps } from "react";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import WaveformPlayer from "./WaveformPlayer";
import type { DesktopApi } from "./lib/backend";

const file = { id: 1, libraryId: "fixture", path: "E:/synthetic.wav", fileName: "synthetic.wav", extension: "wav", parentPath: "E:/", sizeBytes: 100, score: null, available: true };
const preview = { path: "E:/proxy.wav", fileId: 1, duration: 1, peaks: [.2, .6], sourceIdentity: "source-1" };
const clip = { token: "clip-1", path: "E:/clip.wav", previewPath: "E:/clip-proxy.wav", duration: .45, channels: 2, sampleRate: 48000 };

function setup(overrides: Partial<ComponentProps<typeof WaveformPlayer>> = {}) {
  const props = { file, preview, audioRef: createRef<HTMLAudioElement>(), onPlayed: vi.fn(), api: {
    toAssetUrl: (path: string) => path, request: vi.fn().mockResolvedValue(clip),
    transferClip: vi.fn().mockResolvedValue({ status: "copied", effect: 1 }), transferFiles: vi.fn().mockResolvedValue({ status: "cancelled", effect: 0 }),
  } as unknown as DesktopApi, ...overrides };
  const rendered = render(<WaveformPlayer {...props} />);
  return { ...rendered, props, main: props.audioRef.current!, region: screen.getByLabelText("选区音频预览") as HTMLAudioElement,
    update: (changes: Partial<typeof props>) => { Object.assign(props, changes); rendered.rerender(<WaveformPlayer {...props} />); } };
}
function bounds(start = ".2", end = ".65") {
  fireEvent.change(screen.getByLabelText("选区起点（秒）"), { target: { value: start } });
  fireEvent.change(screen.getByLabelText("选区终点（秒）"), { target: { value: end } });
}
async function flush() { await act(async () => {}); }
async function prepare() { bounds(); await act(async () => { await vi.advanceTimersByTimeAsync(300); }); }
async function space(target: Element = document.body) { fireEvent.keyDown(target, { key: " ", code: "Space" }); fireEvent.keyUp(target, { key: " ", code: "Space" }); await flush(); }
function surface() {
  const waveform = screen.getByLabelText("音频波形");
  waveform.setPointerCapture = vi.fn(); waveform.hasPointerCapture = vi.fn().mockReturnValue(false); waveform.releasePointerCapture = vi.fn();
  waveform.getBoundingClientRect = () => ({ left: 0, width: 100, top: 0, height: 60, right: 100, bottom: 60, x: 0, y: 0, toJSON() {} });
  return waveform;
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  vi.stubGlobal("PointerEvent", class extends MouseEvent {
    pointerId: number;
    constructor(type: string, options: PointerEventInit = {}) { super(type, options); this.pointerId = options.pointerId ?? 1; }
  });
  vi.spyOn(HTMLMediaElement.prototype, "play").mockImplementation(function (this: HTMLMediaElement) {
    Object.defineProperty(this, "paused", { configurable: true, value: false }); fireEvent.play(this); return Promise.resolve();
  });
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(function (this: HTMLMediaElement) {
    const wasPaused = this.paused;
    Object.defineProperty(this, "paused", { configurable: true, value: true }); if (!wasPaused) fireEvent.pause(this);
  });
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

describe("selection-authoritative transport", () => {
  it.each(["selection", "whole"])("previews and hands off the reversed %s without changing the original", async (scope) => {
    const { props, main, region } = setup();
    vi.mocked(props.api.request!).mockImplementation(async (method, params) => method === "prepare_clip"
      ? params?.reverse ? { ...clip, token: "reverse-token", previewPath: "E:/reverse-proxy.wav", reversed: true } : clip : null);
    if (scope === "selection") await prepare();
    const reverse = screen.getByRole("button", { name: "反向" });
    fireEvent.click(reverse);
    expect(reverse).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "播放" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "拖动原文件到 DAW" })).toBeDisabled();
    fireEvent.dragStart(screen.getByRole("button", { name: "拖动反向片段到 DAW" }));
    expect(props.api.transferClip).not.toHaveBeenCalled();
    await act(async () => { await vi.advanceTimersByTimeAsync(300); });
    expect(props.api.request).toHaveBeenCalledWith("prepare_clip", {
      file_id: 1, start: scope === "selection" ? .2 : 0, end: scope === "selection" ? .65 : 1, source_identity: "source-1", reverse: true,
    });
    expect(region).toHaveAttribute("src", "E:/reverse-proxy.wav");
    await space();
    expect(main.paused).toBe(true);
    expect(region.paused).toBe(false);
    fireEvent.dragStart(screen.getByRole("button", { name: "拖动反向片段到 DAW" }));
    await flush();
    expect(props.api.transferClip).toHaveBeenCalledWith("reverse-token", false);
    expect(props.api.transferFiles).not.toHaveBeenCalled();
    fireEvent.click(reverse);
    expect(reverse).toHaveAttribute("aria-pressed", "false");
    expect(region.paused).toBe(true);
    fireEvent.click(reverse);
    await act(async () => { await vi.advanceTimersByTimeAsync(300); });
    expect(screen.getByRole("button", { name: "拖动反向片段到 DAW" })).toBeEnabled();
    expect(vi.mocked(props.api.request!).mock.calls.filter(([, params]) => params?.reverse)).toHaveLength(1);
  });
  it("does not play or export a forward artifact returned for a reverse request", async () => {
    const { props } = setup();
    fireEvent.click(screen.getByRole("button", { name: "反向" }));
    await act(async () => { await vi.advanceTimersByTimeAsync(300); });
    expect(screen.getByRole("alert")).toHaveTextContent("方向不匹配");
    expect(screen.getByRole("button", { name: "播放" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "拖动反向片段到 DAW" })).toBeDisabled();
    expect(props.api.transferClip).not.toHaveBeenCalled();
  });
  it.each(["button", "Space"])("%s chooses the prepared region instead of the previous full-file cursor", async (entry) => {
    const { main, region } = setup(); await prepare(); main.currentTime = .9;
    if (entry === "button") { fireEvent.click(screen.getByRole("button", { name: "播放" })); await flush(); } else await space();
    expect(vi.mocked(HTMLMediaElement.prototype.play).mock.instances).toEqual([region]);
    expect(region.currentTime).toBe(0); expect(main.paused).toBe(true); expect(region.loop).toBe(false);
    expect(screen.getByLabelText("播放时间")).toHaveTextContent("0.200 / 1.000 s");
  });

  it.each(["pending", "failed", "invalid", "empty", "no identity", "no proxy"])("never falls back to full audio for a %s selection", async (state) => {
    const { main, props, update } = setup();
    if (state === "pending") vi.mocked(props.api.request!).mockImplementation(() => new Promise(() => {}));
    if (state === "failed") vi.mocked(props.api.request!).mockRejectedValue(new Error("prepare failed"));
    if (state === "no proxy") vi.mocked(props.api.request!).mockResolvedValue({ ...clip, previewPath: undefined });
    if (state === "no identity") update({ preview: { ...preview, sourceIdentity: undefined } });
    await prepare();
    if (state === "invalid") bounds(".8", ".4");
    if (state === "empty") bounds("", ".65");
    const transport = screen.getByRole("button", { name: "播放" });
    expect(transport).toBeDisabled(); expect(transport.getAttribute("title")).toBeTruthy();
    await space(); fireEvent.click(transport); fireEvent.canPlay(main); await flush();
    expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
  });

  it.each(["numeric", "pointer"])("pauses main audio immediately on a %s range change", async (entry) => {
    const { main, region } = setup(); await space(); expect(main.paused).toBe(false);
    if (entry === "numeric") bounds();
    else {
      const waveform = surface();
      fireEvent.pointerDown(waveform, { button: 0, buttons: 1, clientX: 20 });
      fireEvent.pointerMove(waveform, { buttons: 1, clientX: 65 });
    }
    expect(main.paused).toBe(true); expect(region.paused).toBe(true);
    expect(screen.queryByRole("button", { name: "暂停" })).not.toBeInTheDocument();
  });

  it.each(["numeric", "invalid", "resize", "move", "clear"])("pauses region audio and invalidates playback on %s", async (entry) => {
    const { main, region } = setup(); await prepare();
    fireEvent.click(screen.getByRole("button", { name: "播放选区" })); await flush();
    region.currentTime = .1;
    if (entry === "numeric") bounds(".25", ".7");
    if (entry === "invalid") bounds(".8", ".4");
    if (entry === "clear") fireEvent.click(screen.getByRole("button", { name: "清除选区" }));
    if (entry === "resize" || entry === "move") {
      const waveform = surface();
      fireEvent.pointerDown(entry === "resize" ? screen.getByLabelText("拖动选区终点") : waveform, { button: 0, buttons: 1, clientX: 65, altKey: entry === "move" });
      fireEvent.pointerMove(waveform, { buttons: 1, clientX: 75, altKey: entry === "move" });
    }
    expect(main.paused).toBe(true); expect(region.paused).toBe(true);
    fireEvent.play(region); expect(region.paused).toBe(true);
  });

  it("stops at the nonlooping region end and ignores late main clock events", async () => {
    const { main, region } = setup(); await prepare();
    fireEvent.click(screen.getByRole("button", { name: "播放选区" })); await flush();
    expect(region.loop).toBe(false); region.currentTime = .45;
    Object.defineProperty(region, "paused", { configurable: true, value: true });
    fireEvent.ended(region); main.currentTime = .9; fireEvent.timeUpdate(main); await flush();
    expect(screen.getByRole("button", { name: "播放" })).toBeEnabled();
    expect(screen.getByLabelText("播放时间")).toHaveTextContent("0.650 / 1.000 s");
    expect(HTMLMediaElement.prototype.play).toHaveBeenCalledTimes(1);
    await space(); expect(region.currentTime).toBe(0); expect(main.paused).toBe(true);
  });

  it("can audition a ready region without the full-file proxy", async () => {
    const { main, region } = setup({ preview: { ...preview, path: "" } }); await prepare();
    expect(screen.getByRole("button", { name: "播放选区" })).toBeEnabled();
    await space(); expect(region.paused).toBe(false); expect(main.paused).toBe(true);
  });

  it("does not let delayed autoplay or its play completion revive full audio after range edits", async () => {
    let resolve!: () => void;
    vi.mocked(HTMLMediaElement.prototype.play).mockReturnValue(new Promise<void>((done) => { resolve = done; }));
    const { main, props } = setup({ autoPlaySignal: 1 }); fireEvent.canPlay(main); bounds();
    fireEvent.play(main); expect(main.paused).toBe(true);
    await act(async () => { resolve(); }); fireEvent.canPlay(main); await flush();
    expect(HTMLMediaElement.prototype.play).toHaveBeenCalledTimes(1); expect(props.onPlayed).not.toHaveBeenCalled();
  });

  it("routes a new same-source audition signal to the existing selection", async () => {
    const { main, region, update } = setup(); await prepare(); fireEvent.canPlay(main); update({ autoPlaySignal: 1 }); await flush();
    expect(vi.mocked(HTMLMediaElement.prototype.play).mock.instances).toEqual([region]); expect(region.currentTime).toBe(0);
  });
});

describe("Space owns transport rather than focused controls", () => {
  it.each([false, true])("resumes whole-file playback and seeks without stopping (reverse=%s)", async (reversed) => {
    const { props, main, region } = setup();
    if (reversed) {
      vi.mocked(props.api.request!).mockResolvedValue({ ...clip, previewPath: "E:/reverse-proxy.wav", reversed: true });
      fireEvent.click(screen.getByRole("button", { name: "反向" }));
      await act(async () => { await vi.advanceTimersByTimeAsync(300); });
    }
    const audio = reversed ? region : main;
    await space();
    audio.currentTime = .25;
    fireEvent.timeUpdate(audio);
    await space();
    expect(audio.paused).toBe(true);
    await space();
    expect(audio.paused).toBe(false);
    expect(audio.currentTime).toBe(.25);

    const waveform = surface();
    fireEvent.pointerDown(waveform, { button: 0, buttons: 1, clientX: 60 });
    if (reversed) expect(region).toHaveAttribute("src", "E:/reverse-proxy.wav");
    fireEvent.pointerUp(waveform, { button: 0, clientX: 60 });
    expect(audio.currentTime).toBe(.6);
    expect(audio.paused).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "停止" }));
    await flush();
    expect(audio.paused).toBe(true);
    expect(audio.currentTime).toBe(0);
  });

  it.each(["selection", "whole"])("plays and pauses the reversed %s with Space while Reverse keeps focus", async (scope) => {
    const { props, main, region } = setup();
    vi.mocked(props.api.request!).mockResolvedValue({ ...clip, token: "reverse-token", previewPath: "E:/reverse-proxy.wav", reversed: true });
    if (scope === "selection") bounds();
    const reverse = screen.getByRole("button", { name: "反向" });
    reverse.focus(); fireEvent.click(reverse);
    expect(reverse).toHaveFocus();
    expect(reverse).toHaveAttribute("aria-pressed", "true");
    await act(async () => { await vi.advanceTimersByTimeAsync(300); });
    expect(region).toHaveAttribute("src", "E:/reverse-proxy.wav");

    vi.useRealTimers();
    const user = userEvent.setup();
    await user.keyboard("[Space>3/]");
    expect(reverse).toHaveAttribute("aria-pressed", "true");
    expect(vi.mocked(HTMLMediaElement.prototype.play).mock.instances).toEqual([region]);
    expect(region.paused).toBe(false);
    expect(main.paused).toBe(true);
    await user.keyboard("[Space]");
    expect(reverse).toHaveAttribute("aria-pressed", "true");
    expect(region.paused).toBe(true);
    await user.keyboard("[Enter]");
    expect(reverse).toHaveAttribute("aria-pressed", "false");
  });

  it.each(["button", "role-button", "checkbox"])("intercepts Space on a nested history-tree %s without activating its action", async (kind) => {
    const user = userEvent.setup({ delay: null });
    const { main, region } = setup(); await prepare(); vi.useRealTimers();
    const treeitem = document.createElement("div"); treeitem.setAttribute("role", "treeitem");
    const control = document.createElement(kind === "button" ? "button" : kind === "checkbox" ? "input" : "div");
    control.setAttribute("aria-label", "删除搜索分支"); control.tabIndex = 0;
    if (kind === "checkbox") control.setAttribute("type", "checkbox");
    if (kind === "role-button") control.setAttribute("role", "button");
    const action = vi.fn(); control.addEventListener("click", action);
    treeitem.append(control); document.body.append(treeitem); control.focus();
    try {
      await user.keyboard("[Space>3/]");
      expect(action).not.toHaveBeenCalled(); expect(main.paused).toBe(true); expect(region.paused).toBe(false);
      expect(HTMLMediaElement.prototype.play).toHaveBeenCalledTimes(1);
      if (kind === "checkbox") expect(control).not.toBeChecked();
    } finally { treeitem.remove(); }
  });

  it.each(["清除选区", "停止", "放大选区", "显示全波形", "播放选区", "复制裁剪片段", "拖动选区到 DAW", "拖动原文件到 DAW", "循环选区"])("suppresses repeated keydown and keyup activation on %s", async (name) => {
    const user = userEvent.setup({ delay: null });
    const { main, region, props } = setup(); await prepare();
    vi.useRealTimers();
    const control = screen.getByRole(name === "循环选区" ? "checkbox" : "button", { name });
    const click = vi.fn(); control.addEventListener("click", click); control.focus();
    const events: KeyboardEvent[] = [];
    const observe = (event: KeyboardEvent) => { events.push(event); };
    window.addEventListener("keydown", observe); window.addEventListener("keyup", observe);
    await user.keyboard("[Space>3/]");
    window.removeEventListener("keydown", observe); window.removeEventListener("keyup", observe);
    expect(events).toHaveLength(4); expect(events.every((event) => event.defaultPrevented)).toBe(true);
    expect(click).not.toHaveBeenCalled(); expect(main.paused).toBe(true); expect(region.paused).toBe(false);
    expect(HTMLMediaElement.prototype.play).toHaveBeenCalledTimes(1);
    expect(screen.getByLabelText("选区起点（秒）")).toHaveValue(.2); expect(screen.getByLabelText("选区终点（秒）")).toHaveValue(.65);
    expect(screen.getByRole("checkbox", { name: "循环选区" })).not.toBeChecked();
    expect(props.api.transferClip).not.toHaveBeenCalled(); expect(props.api.transferFiles).not.toHaveBeenCalled();
    region.currentTime = .1; await user.keyboard("[Space]");
    expect(region.paused).toBe(true); expect(region.currentTime).toBe(.1);
    await user.keyboard("[Space]"); expect(region.paused).toBe(false); expect(region.currentTime).toBe(0);
  });

  it("pauses after clicking Play selection, and plays the selection after clicking Stop", async () => {
    const user = userEvent.setup({ delay: null });
    const { region } = setup(); await prepare();
    vi.useRealTimers();
    await user.click(screen.getByRole("button", { name: "播放选区" })); region.currentTime = .1;
    await user.keyboard("[Space]"); expect(region.paused).toBe(true); expect(region.currentTime).toBe(.1);
    await user.click(screen.getByRole("button", { name: "停止" })); await user.keyboard("[Space]");
    expect(region.paused).toBe(false); expect(region.currentTime).toBe(0);
  });

  it("changes loop only by explicit click or Enter, not Space, Stop, zoom or reset", async () => {
    const user = userEvent.setup({ delay: null });
    const { region } = setup(); await prepare(); const loop = screen.getByRole("checkbox", { name: "循环选区" });
    vi.useRealTimers();
    await user.click(loop); expect(loop).toBeChecked(); expect(region.loop).toBe(true);
    await user.keyboard("[Space]"); expect(loop).toBeChecked(); expect(region.paused).toBe(false);
    for (const name of ["停止", "放大选区", "显示全波形"]) await user.click(screen.getByRole("button", { name }));
    expect(loop).toBeChecked(); loop.focus(); await user.keyboard("[Enter]");
    expect(loop).not.toBeChecked(); expect(region.loop).toBe(false);
    await user.click(screen.getByRole("button", { name: "播放选区" })); region.currentTime = .45;
    Object.defineProperty(region, "paused", { configurable: true, value: true }); fireEvent.ended(region);
    expect(screen.getByLabelText("播放时间")).toHaveTextContent("0.650 / 1.000 s");
  });

  it.each(["input", "textarea", "select", "contenteditable", "menu", "menubar", "menuitem", "menuitemcheckbox", "menuitemradio", "combobox", "listbox", "dialog"])("retains typing and menu/modal exemptions for %s", async (kind) => {
    setup();
    const target = document.createElement(["input", "textarea", "select"].includes(kind) ? kind : "div");
    if (kind === "contenteditable") target.setAttribute("contenteditable", "true");
    else if (!["input", "textarea", "select"].includes(kind)) target.setAttribute("role", kind);
    const child = document.createElement("button"); target.append(child); document.body.append(target);
    try {
      expect(fireEvent.keyDown(child, { code: "Space", key: " " })).toBe(true);
      expect(fireEvent.keyUp(child, { code: "Space", key: " " })).toBe(true);
      expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
    } finally { target.remove(); }
  });

  it("does not start underlying audio while a visible modal is open", async () => {
    setup(); const modal = document.createElement("div"); modal.setAttribute("role", "dialog"); modal.setAttribute("aria-modal", "true"); document.body.append(modal);
    try { await space(screen.getByRole("button", { name: "清除选区" })); expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled(); } finally { modal.remove(); }
  });
});

describe("control prerequisites and affordances", () => {
  it("disables prepared-clip delivery when the source becomes unavailable", async () => {
    const { update } = setup(); await prepare(); update({ file: { ...file, available: false } });
    for (const name of ["复制裁剪片段", "拖动选区到 DAW", "拖动原文件到 DAW", "播放", "播放选区"]) {
      const control = screen.getByRole("button", { name }); expect(control).toBeDisabled(); expect(control.getAttribute("title")).toMatch(/不可用/);
    }
    expect(screen.getByRole("button", { name: "拖动选区到 DAW" })).toHaveAttribute("draggable", "false");
  });

  it("keeps export enabled without an audition proxy and explains the playback gate", async () => {
    const { props } = setup(); vi.mocked(props.api.request!).mockResolvedValue({ ...clip, previewPath: undefined }); await prepare();
    expect(screen.getByRole("button", { name: "播放选区" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "播放选区" })).toHaveAttribute("title", expect.stringMatching(/试听/));
    const drag = screen.getByRole("button", { name: "拖动选区到 DAW" }); expect(drag).toBeEnabled(); expect(drag).toHaveAttribute("title", expect.stringMatching(/拖动.*不是点击/));
    fireEvent.click(drag); expect(props.api.transferClip).not.toHaveBeenCalled(); fireEvent.dragStart(drag); await flush();
    expect(props.api.transferClip).toHaveBeenCalledWith("clip-1", false);
    expect(screen.getByRole("button", { name: "复制裁剪片段" })).toBeEnabled();
  });
});

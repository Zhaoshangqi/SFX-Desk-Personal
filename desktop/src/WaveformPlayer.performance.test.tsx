import { createRef, Profiler, type ComponentProps } from "react";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterAll, afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import WaveformPlayer from "./WaveformPlayer";
import type { DesktopApi } from "./lib/backend";

let now = 0;
let frameSequence = 0;
const frames = new Map<number, FrameRequestCallback>();
const metrics: Record<string, Record<string, number>> = {};
const file = { id: 1, libraryId: "library", path: "E:/clock-fixture.wav", fileName: "clock-fixture.wav", extension: "wav", parentPath: "E:/", sizeBytes: 12, score: null };

function setup() {
  let peakReads = 0;
  const channelPeaks = Array.from({ length: 8 }, (_, channel) => Array.from({ length: 600 }, (_, index) => (channel + index % 5) / 12));
  for (const channel of channelPeaks) for (let index = 0; index < channel.length; index++) {
    const value = channel[index];
    Object.defineProperty(channel, index, { get: () => { peakReads++; return value; }, configurable: true });
  }
  const commits: string[] = [];
  const props: ComponentProps<typeof WaveformPlayer> = {
    file, preview: { path: "E:/clock-preview.wav", fileId: 1, sourceIdentity: "clock-source", duration: 10, channels: 8, sampleRate: 48000, peaks: [.2, .4], channelPeaks },
    api: { toAssetUrl: (path: string) => path, request: vi.fn().mockResolvedValue({ token: "clock-clip", path: "E:/clip.wav", previewPath: "E:/clip-preview.wav", duration: 2, channels: 8, sampleRate: 48000 }) } as unknown as DesktopApi,
    audioRef: createRef<HTMLAudioElement>(), onPlayed: vi.fn(),
  };
  const element = () => <Profiler id="waveform" onRender={(_id, phase) => commits.push(phase)}><WaveformPlayer {...props} /></Profiler>;
  const result = render(element());
  return { ...result, props, main: props.audioRef.current!, region: screen.getByLabelText("选区音频预览") as HTMLAudioElement, commits,
    peakReads: () => peakReads, reset: () => { peakReads = 0; commits.length = 0; },
    update: (changes: Partial<typeof props>) => { Object.assign(props, changes); result.rerender(element()); } };
}
function playhead() { return screen.getByLabelText("音频波形").querySelector<HTMLElement>(".waveform-playhead")!; }
function positionPercent() { const head = playhead(); return Number.parseFloat(head.style.transform.replace("translateX(", "") || head.style.left); }
function frame(time: number) {
  now = time;
  const pending = [...frames.values()];
  frames.clear();
  act(() => { pending.forEach((callback) => callback(time)); });
}
async function play() { await act(async () => { fireEvent.click(screen.getByRole("button", { name: "播放" })); }); }
async function selectRegion() {
  fireEvent.change(screen.getByLabelText("选区起点（秒）"), { target: { value: "2" } });
  fireEvent.change(screen.getByLabelText("选区终点（秒）"), { target: { value: "4" } });
  await act(async () => { await vi.advanceTimersByTimeAsync(300); });
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "播放选区" })); });
}

beforeEach(() => {
  now = 0; frameSequence = 0; frames.clear();
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  vi.spyOn(performance, "now").mockImplementation(() => now);
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => { const id = ++frameSequence; frames.set(id, callback); return id; });
  vi.stubGlobal("cancelAnimationFrame", (id: number) => frames.delete(id));
  vi.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
  vi.spyOn(HTMLMediaElement.prototype, "play").mockImplementation(function (this: HTMLMediaElement) {
    Object.defineProperty(this, "paused", { configurable: true, value: false }); fireEvent.play(this); return Promise.resolve();
  });
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(function (this: HTMLMediaElement) {
    const wasPaused = this.paused;
    Object.defineProperty(this, "paused", { configurable: true, value: true }); if (!wasPaused) fireEvent.pause(this);
  });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); vi.useRealTimers(); });
afterAll(async () => {
  const { env } = await vi.importActual<{ env: Record<string, string | undefined> }>("node:process");
  const root = env.SFX_DESK_PROJECT_ROOT;
  if (!root || !/^E:[\\/]/i.test(root)) return;
  const { writeFileSync } = await vi.importActual<{ writeFileSync: (path: string, contents: string) => void }>("node:fs");
  writeFileSync(`${root}/.cache/temp/waveform-performance-metrics.json`, JSON.stringify(metrics, null, 2));
});

describe("bounded waveform animation work", () => {
  it("does not re-render the player or reread 4800 peaks for ten native clock updates", () => {
    const fixture = setup();
    const paths = screen.getByLabelText("音频波形").querySelectorAll("path").length;
    const rects = screen.getByLabelText("音频波形").querySelectorAll("rect").length;
    fixture.reset();
    for (let tick = 1; tick <= 10; tick++) { fixture.main.currentTime = tick / 10; fireEvent.timeUpdate(fixture.main); }
    metrics.nativeClock = { channels: 8, peaks: 4800, ticks: 10, paths, rects, commits: fixture.commits.length, peakReads: fixture.peakReads() };
    expect(fixture.commits).toHaveLength(0);
    expect(fixture.peakReads()).toBe(0);
    expect(positionPercent()).toBe(10);
  });
  it("reuses channel geometry during volume changes, zoom and parent rerenders", () => {
    const fixture = setup(); fixture.reset();
    for (let change = 1; change <= 5; change++) fireEvent.change(screen.getByRole("slider", { name: "音量" }), { target: { value: String(change / 10) } });
    fireEvent.click(screen.getByRole("button", { name: "放大选区" }));
    fixture.update({ onPlayed: vi.fn() });
    metrics.controlGeometry = { changes: 7, peakReads: fixture.peakReads() };
    expect(fixture.peakReads()).toBe(0);
    expect(screen.getAllByRole("img", { name: /^声道 / })).toHaveLength(8);
  });
  it("samples real media time on every frame, bounds time text writes, and never extrapolates stalled audio", async () => {
    const fixture = setup(); await play(); fixture.reset();
    const time = screen.getByLabelText("播放时间");
    let textWrites = 0;
    const observer = new MutationObserver((records) => { textWrites += records.length; });
    observer.observe(time, { childList: true, characterData: true, subtree: true });
    const positions = new Set<number>();
    for (let tick = 1; tick <= 60; tick++) {
      fixture.main.currentTime = tick / 60;
      frame(tick * 1000 / 60);
      positions.add(positionPercent());
      await act(async () => {});
    }
    observer.disconnect();
    metrics.animation = { frames: 60, distinctPositions: positions.size, commits: fixture.commits.length, peakReads: fixture.peakReads(), textWrites };
    expect(positions.size).toBe(60);
    expect(positionPercent()).toBeCloseTo(10);
    expect(fixture.commits).toHaveLength(0);
    expect(fixture.peakReads()).toBe(0);
    expect(textWrites).toBeGreaterThan(0); expect(textWrites).toBeLessThanOrEqual(10);
    frame(2000); expect(positionPercent()).toBeCloseTo(10);
    expect(frames.size).toBe(1);
  });
  it("tracks region-relative time and shared zoom, then freezes on pause and seeks while idle", async () => {
    const fixture = setup(); await selectRegion();
    fireEvent.click(screen.getByRole("button", { name: "放大选区" }));
    fixture.region.currentTime = .5; frame(100);
    expect(positionPercent()).toBeCloseTo(25);
    fireEvent.click(screen.getByRole("button", { name: "暂停" }));
    expect(frames.size).toBe(0);
    fixture.region.currentTime = 1.5; frame(200);
    expect(positionPercent()).toBeCloseTo(25);
    fireEvent.click(screen.getByRole("button", { name: "停止" }));
    expect(positionPercent()).toBe(0);
    fixture.main.currentTime = 3; fireEvent.timeUpdate(fixture.main);
    expect(positionPercent()).toBeCloseTo(50);
    expect(screen.getByLabelText("播放时间")).toHaveTextContent("3.000 / 10.000 s");
  });
  it("flushes exact paused/ended time and resumes without a second frame loop", async () => {
    const fixture = setup(); await play();
    fixture.main.currentTime = .08; frame(16);
    fireEvent.click(screen.getByRole("button", { name: "暂停" }));
    expect(screen.getByLabelText("播放时间")).toHaveTextContent("0.080 / 10.000 s");
    expect(frames.size).toBe(0);
    await play(); expect(frames.size).toBe(1);
    fixture.main.currentTime = 10; fireEvent.ended(fixture.main);
    expect(screen.getByLabelText("播放时间")).toHaveTextContent("10.000 / 10.000 s");
    expect(positionPercent()).toBe(100); expect(frames.size).toBe(0);
  });
  it("follows actual region loop wrap without extrapolation or main-time contamination", async () => {
    const fixture = setup(); await selectRegion();
    fireEvent.click(screen.getByRole("checkbox", { name: "循环选区" }));
    fixture.region.currentTime = 1.9; frame(100);
    expect(positionPercent()).toBeCloseTo(39);
    fixture.region.currentTime = .1; fixture.main.currentTime = 8; frame(200);
    expect(positionPercent()).toBeCloseTo(21);
    fireEvent.timeUpdate(fixture.main);
    expect(positionPercent()).toBeCloseTo(21);
    expect(frames.size).toBe(1);
  });
  it("bounds text work even if native time events also arrive every frame", async () => {
    const fixture = setup(); await play(); fixture.reset();
    let textWrites = 0;
    const observer = new MutationObserver((records) => { textWrites += records.length; });
    observer.observe(screen.getByLabelText("播放时间"), { childList: true, characterData: true, subtree: true });
    for (let tick = 1; tick <= 60; tick++) {
      now = tick * 1000 / 60;
      fixture.main.currentTime = tick / 60;
      fireEvent.timeUpdate(fixture.main); frame(now);
      await act(async () => {});
    }
    observer.disconnect();
    expect(textWrites).toBeLessThanOrEqual(10);
    expect(fixture.commits).toHaveLength(0);
    expect(fixture.peakReads()).toBe(0);
  });
  it("replaces cached geometry when channel data changes instead of retaining a stale waveform", () => {
    const fixture = setup();
    const path = screen.getByLabelText("音频波形").querySelector("path")!.getAttribute("d");
    fixture.update({ preview: { ...fixture.props.preview, channels: 1, channelPeaks: [[.99, .01]] } });
    expect(screen.getAllByRole("img", { name: /^声道 / })).toHaveLength(1);
    expect(screen.getByLabelText("音频波形").querySelector("path")!.getAttribute("d")).not.toBe(path);
  });
  it.each(["source", "api", "stop", "inactive", "unmount"])("cancels and invalidates queued frames on %s", async (change) => {
    const fixture = setup(); await play();
    const staleFrame = [...frames.values()][0];
    expect(staleFrame).toBeTypeOf("function");
    if (change === "source") fixture.update({ file: { ...file, id: 2, path: "E:/next.wav" }, preview: { ...fixture.props.preview, fileId: 2, sourceIdentity: "next-source" } });
    if (change === "api") fixture.update({ api: { ...fixture.props.api } });
    if (change === "stop") fixture.update({ stopSignal: 1 });
    if (change === "inactive") fixture.update({ active: false });
    if (change === "unmount") fixture.unmount();
    await act(async () => {});
    expect(frames.size).toBe(0);
    fixture.main.currentTime = 8;
    act(() => staleFrame(900));
    expect(frames.size).toBe(0);
    if (change !== "unmount") expect(positionPercent()).toBe(0);
  });
  it("suspends frames in a hidden document and resamples on visibility without extra play requests", async () => {
    const fixture = setup(); await play();
    vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
    fireEvent(document, new Event("visibilitychange"));
    expect(frames.size).toBe(0);
    fixture.main.currentTime = 4;
    vi.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
    fireEvent(document, new Event("visibilitychange"));
    frame(1000);
    expect(positionPercent()).toBe(40); expect(frames.size).toBe(1);
    expect(HTMLMediaElement.prototype.play).toHaveBeenCalledTimes(1);
    expect(fixture.props.onPlayed).toHaveBeenCalledTimes(1);
  });
});

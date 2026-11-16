import { createRef } from "react";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import WaveformPlayer from "./WaveformPlayer";
import type { DesktopApi } from "./lib/backend";

let context: { currentTime: number; state: string; resume: ReturnType<typeof vi.fn>; createGain: ReturnType<typeof vi.fn>; close: ReturnType<typeof vi.fn> };
const ramps: ReturnType<typeof vi.fn>[] = [];
beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  ramps.length = 0;
  context = { currentTime: 0, state: "running", resume: vi.fn().mockResolvedValue(undefined), close: vi.fn().mockResolvedValue(undefined), createGain: vi.fn(() => {
    const ramp = vi.fn(); ramps.push(ramp);
    return { connect: vi.fn(), disconnect: vi.fn(), gain: { value: 0, cancelScheduledValues: vi.fn(), setValueAtTime: vi.fn(), linearRampToValueAtTime: ramp } };
  }) };
  vi.stubGlobal("AudioContext", class { constructor() { return Object.assign(context, { destination: {}, createMediaElementSource: () => ({ connect: vi.fn(), disconnect: vi.fn() }) }); } });
  vi.spyOn(HTMLMediaElement.prototype, "play").mockImplementation(function (this: HTMLMediaElement) {
    const wasPaused = this.paused;
    Object.defineProperty(this, "paused", { configurable: true, value: false });
    if (wasPaused) { fireEvent.play(this); fireEvent.playing(this); }
    return Promise.resolve();
  });
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(function (this: HTMLMediaElement) {
    const wasPaused = this.paused; Object.defineProperty(this, "paused", { configurable: true, value: true });
    if (!wasPaused) fireEvent.pause(this);
  });
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

async function setup() {
  const audioRef = createRef<HTMLAudioElement>();
  const api = { toAssetUrl: (path: string) => path, request: vi.fn().mockResolvedValue({ token: "export", previewPath: "E:/region.wav", duration: 2 }),
    scheduledRequest: vi.fn((_method: string, params: Record<string, unknown>) => Object.assign(Promise.resolve({ fileId: 1, sourceIdentity: "source-1", duration: Number(params.end) - Number(params.start), previewPath: "E:/region.wav" }), { cancel: vi.fn().mockResolvedValue(undefined) })) } as unknown as DesktopApi;
  const element = (stopSignal = 0) => <WaveformPlayer file={{ id: 1, libraryId: "fixture", path: "E:/source.wav", fileName: "source.wav", extension: "wav", parentPath: "E:/", sizeBytes: 10, score: null }}
    preview={{ fileId: 1, sourceIdentity: "source-1", path: "E:/proxy.wav", duration: 10, peaks: [.5] }} api={api} audioRef={audioRef} stopSignal={stopSignal} onPlayed={() => {}} />;
  const rendered = render(element());
  fireEvent.change(screen.getByLabelText("选区起点（秒）"), { target: { value: "2" } });
  fireEvent.change(screen.getByLabelText("选区终点（秒）"), { target: { value: "4" } });
  await act(async () => {});
  const region = screen.getByLabelText("选区音频预览") as HTMLAudioElement;
  return { ...rendered, region, main: audioRef.current!, stopExternal: () => rendered.rerender(element(1)) };
}
async function space() { fireEvent.keyDown(document.body, { code: "Space", key: " " }); await act(async () => {}); }

it("fades manual selected pause and only rewinds after the Stop fade completes", async () => {
  const { region } = await setup(); await space();
  expect(ramps.at(-1)).toHaveBeenLastCalledWith(1, .005);
  region.currentTime = .7; await space();
  expect(ramps.at(-1)).toHaveBeenLastCalledWith(0, .005);
  expect(region.paused).toBe(false);
  expect(screen.getByRole("button", { name: /^播放$/ })).toBeEnabled();
  await act(async () => vi.advanceTimersByTime(12)); expect(region.paused).toBe(true);
  await space(); expect(region.currentTime).toBe(0);
  region.currentTime = .8; fireEvent.click(screen.getByRole("button", { name: "停止" }));
  expect(region.currentTime).toBe(.8);
  await act(async () => vi.advanceTimersByTime(12));
  expect(region.currentTime).toBe(0); expect(region.paused).toBe(true);
  expect(screen.getByLabelText("播放时间")).toHaveTextContent("2.000 / 10.000 s");
});

it("a rapid Space restart is not stopped by the previous fade callback", async () => {
  const { region } = await setup(); await space(); await space(); await space();
  await act(async () => vi.advanceTimersByTime(20));
  expect(region.paused).toBe(false); expect(region.currentTime).toBe(0);
  expect(ramps.at(-1)).toHaveBeenLastCalledWith(1, .005);
  expect(screen.getByRole("button", { name: "暂停" })).toBeEnabled();
});

it("closes the audio route and cancels a delayed Stop on unmount", async () => {
  const fixture = await setup(); await space();
  fireEvent.click(screen.getByRole("button", { name: "停止" })); fixture.unmount();
  await act(async () => vi.advanceTimersByTime(20));
  expect(fixture.region.paused).toBe(true); expect(context.close).toHaveBeenCalledOnce();
});

it("fades before retriggering an audible selected preview instead of immediately rewinding", async () => {
  const { region } = await setup(); await space(); context.currentTime = .1; region.currentTime = .7;
  fireEvent.click(screen.getByRole("button", { name: "播放选区" })); await act(async () => {});
  expect(region.currentTime).toBe(.7);
  expect(ramps.at(-1)).toHaveBeenLastCalledWith(0, .10500000000000001);
  context.currentTime = .112; await act(async () => vi.advanceTimersByTime(12));
  expect(region.currentTime).toBe(0); expect(region.paused).toBe(false);
  expect(ramps.at(-1)).toHaveBeenLastCalledWith(1, .117);
});

it("applies the same fade to an external playback handoff stop", async () => {
  const fixture = await setup(); await space(); context.currentTime = .1;
  fixture.stopExternal();
  expect(fixture.region.paused).toBe(false);
  expect(ramps.at(-1)).toHaveBeenLastCalledWith(0, .10500000000000001);
  await act(async () => vi.advanceTimersByTime(12)); expect(fixture.region.paused).toBe(true);
});

it("ignores a queued old pause event after the selected restart is already playing", async () => {
  const { region } = await setup(); await space(); context.currentTime = .1;
  vi.mocked(HTMLMediaElement.prototype.pause).mockImplementation(function (this: HTMLMediaElement) {
    const wasPaused = this.paused; Object.defineProperty(this, "paused", { configurable: true, value: true });
    if (!wasPaused) setTimeout(() => fireEvent.pause(this), 0);
  });
  fireEvent.click(screen.getByRole("button", { name: "播放选区" }));
  context.currentTime = .12; await act(async () => vi.advanceTimersByTime(20));
  expect(region.paused).toBe(false); expect(screen.getByRole("button", { name: "暂停" })).toBeEnabled();
});

it("keeps the restart intent when the old region naturally ends during its fade", async () => {
  const { region } = await setup(); await space(); context.currentTime = .1;
  fireEvent.click(screen.getByRole("button", { name: "播放选区" }));
  region.currentTime = 2; Object.defineProperty(region, "paused", { configurable: true, value: true }); fireEvent.ended(region);
  context.currentTime = .12; await act(async () => vi.advanceTimersByTime(20));
  expect(region.currentTime).toBe(0); expect(region.paused).toBe(false);
  expect(screen.getByRole("button", { name: "暂停" })).toBeEnabled();
});

it("ignores a stale ended event dispatched after a new region playback starts", async () => {
  const { region } = await setup(); await space();
  fireEvent.ended(region);
  expect(region.paused).toBe(false); expect(screen.getByRole("button", { name: "暂停" })).toBeEnabled();
});

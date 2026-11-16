import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { PreviewAudioEnvelope } from "./preview-audio-envelope";

function fixture() {
  const gains: Array<{ gain: { value: number; cancelScheduledValues: ReturnType<typeof vi.fn>; setValueAtTime: ReturnType<typeof vi.fn>; linearRampToValueAtTime: ReturnType<typeof vi.fn> }; connect: ReturnType<typeof vi.fn>; disconnect: ReturnType<typeof vi.fn> }> = [];
  const source = { connect: vi.fn(), disconnect: vi.fn() };
  const context = { state: "running", currentTime: 1, destination: {}, resume: vi.fn().mockResolvedValue(undefined), close: vi.fn().mockResolvedValue(undefined),
    createMediaElementSource: vi.fn(() => source), createGain: vi.fn(() => {
      const node = { gain: { value: 1, cancelScheduledValues: vi.fn(), setValueAtTime: vi.fn(), linearRampToValueAtTime: vi.fn() }, connect: vi.fn(), disconnect: vi.fn() };
      gains.push(node); return node;
    }) };
  vi.stubGlobal("AudioContext", class { constructor() { return context; } });
  const element = document.createElement("audio");
  Object.defineProperty(element, "paused", { value: false, configurable: true });
  element.volume = .37;
  element.pause = vi.fn(() => Object.defineProperty(element, "paused", { value: true, configurable: true }));
  return { envelope: new PreviewAudioEnvelope(), context, element, gains, source };
}
beforeEach(() => vi.useFakeTimers());
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

it("ramps down on the audio clock before pausing without changing the user's volume", async () => {
  const { envelope, context, element, gains } = fixture();
  await envelope.prepare(element); envelope.fadeIn(element); context.currentTime += .1;
  const stopped = vi.fn(); envelope.pause(element, stopped);
  expect(element.pause).not.toHaveBeenCalled(); expect(stopped).not.toHaveBeenCalled();
  expect(gains[0].gain.linearRampToValueAtTime).toHaveBeenLastCalledWith(0, context.currentTime + .005);
  expect(element.volume).toBe(.37);
  vi.advanceTimersByTime(12);
  expect(element.pause).toHaveBeenCalledOnce(); expect(stopped).toHaveBeenCalledOnce();
  envelope.dispose();
});

it("does not let a delayed pause or rewind stop a rapid restart", async () => {
  const { envelope, element, context } = fixture();
  await envelope.prepare(element); envelope.fadeIn(element); context.currentTime += .1;
  const rewind = vi.fn(); envelope.pause(element, rewind);
  expect(envelope.isPausing(element)).toBe(true);
  await envelope.prepare(element); envelope.fadeIn(element);
  expect(envelope.isPausing(element)).toBe(false);
  vi.advanceTimersByTime(30);
  expect(element.pause).not.toHaveBeenCalled(); expect(rewind).not.toHaveBeenCalled();
  expect(context.createMediaElementSource).toHaveBeenCalledOnce();
  envelope.dispose();
});

it("waits for actual playing before ramping up, without adding a playback timer", async () => {
  const { envelope, element, context, gains } = fixture();
  await envelope.prepare(element);
  expect(gains[0].gain.setValueAtTime).toHaveBeenLastCalledWith(0, 1);
  expect(gains[0].gain.linearRampToValueAtTime).not.toHaveBeenCalled();
  context.currentTime = 4; envelope.fadeIn(element);
  expect(gains[0].gain.linearRampToValueAtTime).toHaveBeenLastCalledWith(1, 4.005);
  expect(vi.getTimerCount()).toBe(0); envelope.dispose();
});

it("cleans pending callbacks and closes the context on material disposal", async () => {
  const { envelope, element, context, source } = fixture();
  await envelope.prepare(element); envelope.fadeIn(element);
  const after = vi.fn(); envelope.pause(element, after); envelope.dispose();
  vi.advanceTimersByTime(30);
  expect(after).not.toHaveBeenCalled(); expect(element.paused).toBe(true);
  expect(context.close).toHaveBeenCalledOnce(); expect(source.disconnect).toHaveBeenCalledOnce();
});

it("keeps the no-WebAudio fallback functional", async () => {
  vi.stubGlobal("AudioContext", undefined);
  const envelope = new PreviewAudioEnvelope(); const element = document.createElement("audio"); element.pause = vi.fn();
  await envelope.prepare(element); envelope.fadeIn(element); const after = vi.fn(); envelope.pause(element, after);
  expect(element.pause).toHaveBeenCalledOnce(); expect(after).toHaveBeenCalledOnce(); envelope.dispose();
});

it("holds the interpolated gain rather than hard-muting when cancelling a partial pause", async () => {
  const { envelope, element, context, gains } = fixture();
  await envelope.prepare(element); envelope.fadeIn(element); context.currentTime = 2;
  envelope.pause(element); context.currentTime = 2.002;
  await envelope.prepare(element);
  const held = gains[0].gain.setValueAtTime.mock.lastCall![0];
  expect(held).toBeCloseTo(.6, 5);
  envelope.fadeIn(element); vi.advanceTimersByTime(30);
  expect(element.pause).not.toHaveBeenCalled(); envelope.dispose();
});

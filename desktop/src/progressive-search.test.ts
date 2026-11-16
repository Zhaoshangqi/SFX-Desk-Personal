import { afterEach, expect, it, vi } from "vitest";
import { pollSearchProgress } from "./progressive-search";

const snapshot = (state = "provisional", revision = 1) => ({ version: 1, state, revision, stage: "ann", results: [], approximate: true, total: null });
afterEach(() => vi.useRealTimers());

it("serializes 250ms polls, tolerates initial missing and ignores repeated or older revisions", async () => {
  vi.useFakeTimers();
  let reply!: (value: unknown) => void;
  const request = vi.fn(() => new Promise<unknown>((resolve) => { reply = resolve; }));
  const publish = vi.fn();
  const stop = pollSearchProgress(request, "unique-token", () => true, publish);
  expect(request).not.toHaveBeenCalled();
  await vi.advanceTimersByTimeAsync(250);
  await vi.advanceTimersByTimeAsync(1000);
  expect(request).toHaveBeenCalledTimes(1);
  reply(snapshot("missing", 0));
  await vi.advanceTimersByTimeAsync(250);
  reply(snapshot("provisional", 2));
  await vi.advanceTimersByTimeAsync(250);
  expect(publish).toHaveBeenCalledTimes(1);
  reply(snapshot("provisional", 1));
  await vi.advanceTimersByTimeAsync(250);
  expect(publish).toHaveBeenCalledTimes(1);
  stop();
  reply(snapshot("provisional", 3));
  await vi.advanceTimersByTimeAsync(1000);
  expect(publish).toHaveBeenCalledTimes(1);
  expect(vi.getTimerCount()).toBe(0);
});

it.each(["failed", "cancelled", "missing"])("clears previews on %s after a preview", async (state) => {
  vi.useFakeTimers();
  const request = vi.fn().mockResolvedValueOnce(snapshot()).mockResolvedValue(snapshot(state, 2));
  const publish = vi.fn();
  pollSearchProgress(request, "token", () => true, publish);
  await vi.advanceTimersByTimeAsync(750);
  expect(publish).toHaveBeenLastCalledWith(null);
  expect(request).toHaveBeenCalledTimes(2);
});

it("keeps preview on complete without treating progress rows as final", async () => {
  vi.useFakeTimers();
  const request = vi.fn().mockResolvedValueOnce(snapshot()).mockResolvedValue(snapshot("complete", 2));
  const publish = vi.fn();
  pollSearchProgress(request, "token", () => true, publish);
  await vi.advanceTimersByTimeAsync(1000);
  expect(publish).toHaveBeenCalledTimes(1);
  expect(request).toHaveBeenCalledTimes(2);
});

it("drops in-flight responses when ownership changes", async () => {
  vi.useFakeTimers();
  let owns = true;
  let reply!: (value: unknown) => void;
  const publish = vi.fn();
  pollSearchProgress(() => new Promise((resolve) => { reply = resolve; }), "token", () => owns, publish);
  await vi.advanceTimersByTimeAsync(250);
  owns = false;
  reply(snapshot());
  await vi.advanceTimersByTimeAsync(1000);
  expect(publish).not.toHaveBeenCalled();
  expect(vi.getTimerCount()).toBe(0);
});

it.each([null, { ...snapshot(), version: 2 }, { ...snapshot(), results: Array(201).fill({}) }])("falls back for malformed progress", async (value) => {
  vi.useFakeTimers();
  const publish = vi.fn();
  const request = vi.fn().mockResolvedValue(value);
  pollSearchProgress(request, "token", () => true, publish);
  await vi.advanceTimersByTimeAsync(1000);
  expect(publish).toHaveBeenLastCalledWith(null);
  expect(request).toHaveBeenCalledTimes(1);
});

import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { createThumbnailQueue, type ThumbnailResult, type ThumbnailState } from "./thumbnail-queue";
import type { DesktopApi } from "./lib/backend";

const file = (id: number) => ({ id, libraryId: "qa", fileName: `${id}.wav`, path: `E:\\qa\\${id}.wav`, parentPath: "E:\\qa", extension: "wav", sizeBytes: 40, score: null });
const result = (id: number): ThumbnailResult => ({ fileId: id, sourceIdentity: "a".repeat(64), peaks: [.1, .4, 0, 1], duration: 2, channels: 2, sampleRate: 48000 });
function harness() {
  const pending: { resolve: (value: ThumbnailResult) => void; reject: (error: Error) => void; cancel: ReturnType<typeof vi.fn> }[] = [];
  const scheduledRequest = vi.fn((_method: string, _params: Record<string, unknown>, _scope: string, _owner?: string) => {
    let resolve!: (value: ThumbnailResult) => void;
    let reject!: (error: Error) => void;
    const promise = new Promise<ThumbnailResult>((accept, fail) => { resolve = accept; reject = fail; });
    const cancel = vi.fn().mockResolvedValue({ status: "requested" });
    pending.push({ resolve, reject, cancel });
    return Object.assign(promise, { cancel });
  });
  const api = { scheduledRequest } as unknown as DesktopApi;
  return { queue: createThumbnailQueue(api, { delay: 20, ttl: 100, capacity: 2 }), scheduledRequest, pending };
}
beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());
const flush = async () => { await vi.advanceTimersByTimeAsync(25); };

it("requests only subscribed files serially in an independent owner scope", async () => {
  const { queue, scheduledRequest, pending } = harness();
  const first = vi.fn();
  queue.subscribe(file(1), first);
  queue.subscribe(file(2), vi.fn());
  expect(scheduledRequest).not.toHaveBeenCalled();
  await flush();
  expect(scheduledRequest).toHaveBeenCalledTimes(1);
  expect(scheduledRequest).toHaveBeenCalledWith("waveform_thumbnail", { file_id: 1 }, "thumbnail", expect.stringMatching(/^thumb-/));
  pending[0].resolve(result(1));
  await flush();
  expect(first).toHaveBeenLastCalledWith({ status: "ready", value: result(1) });
  expect(scheduledRequest).toHaveBeenCalledTimes(2);
});

it("clears pending dispatch timers and resumes only after the last idempotent release", async () => {
  const { queue, scheduledRequest } = harness();
  const leave = queue.subscribe(file(1), vi.fn());
  const resumeFirst = queue.pause();
  const resumeSecond = queue.pause();
  await flush();
  expect(scheduledRequest).not.toHaveBeenCalled();
  resumeFirst(); resumeFirst();
  await flush();
  expect(scheduledRequest).not.toHaveBeenCalled();
  leave(); resumeSecond();
  await flush();
  expect(scheduledRequest).not.toHaveBeenCalled();
  queue.subscribe(file(2), vi.fn());
  await flush();
  expect(scheduledRequest).toHaveBeenCalledTimes(1);
});

it.each(["reject", "throw"])("keeps a preempted operation serial even when cancellation fails: %s", async (failure) => {
  const { queue, scheduledRequest, pending } = harness();
  const listener = vi.fn();
  const leave = queue.subscribe(file(1), listener);
  queue.subscribe(file(2), vi.fn());
  await flush();
  if (failure === "throw") pending[0].cancel.mockImplementation(() => { throw new Error("offline"); });
  else pending[0].cancel.mockRejectedValue(new Error("offline"));
  const resume = queue.pause();
  leave(); resume();
  await flush();
  expect(scheduledRequest).toHaveBeenCalledTimes(1);
  pending[0].resolve(result(1));
  await flush();
  expect(scheduledRequest).toHaveBeenCalledTimes(2);
  expect(scheduledRequest.mock.calls[1][1]).toEqual({ file_id: 2 });
  expect(listener).not.toHaveBeenCalledWith(expect.objectContaining({ status: "ready" }));
});

it("allows one uncancellable legacy thumbnail to settle but holds subsequent requests", async () => {
  let finish!: (value: ThumbnailResult) => void;
  const request = vi.fn(() => new Promise<ThumbnailResult>((resolve) => { finish = resolve; }));
  const queue = createThumbnailQueue({ request } as unknown as DesktopApi, { delay: 20 });
  const listener = vi.fn();
  queue.subscribe(file(1), listener); queue.subscribe(file(2), vi.fn());
  await flush();
  const resume = queue.pause();
  finish(result(1)); await flush();
  expect(listener).toHaveBeenLastCalledWith({ status: "ready", value: result(1) });
  expect(request).toHaveBeenCalledTimes(1);
  resume(); await flush();
  expect(request).toHaveBeenCalledTimes(2);
});

it("does not insert a scroll debounce between already queued visible cache reads", async () => {
  const { queue, pending, scheduledRequest } = harness();
  queue.subscribe(file(1), vi.fn()); queue.subscribe(file(2), vi.fn());
  await flush(); pending[0].resolve(result(1));
  await vi.advanceTimersByTimeAsync(1);
  expect(scheduledRequest).toHaveBeenCalledTimes(2);
});

it("deduplicates columns and cancels only when the last visible subscriber leaves", async () => {
  const { queue, pending, scheduledRequest } = harness();
  const first = vi.fn();
  const second = vi.fn();
  const leaveFirst = queue.subscribe(file(1), first);
  const leaveSecond = queue.subscribe(file(1), second);
  await flush();
  leaveFirst();
  expect(pending[0].cancel).not.toHaveBeenCalled();
  leaveSecond();
  expect(pending[0].cancel).toHaveBeenCalledTimes(1);
  pending[0].resolve(result(1));
  await flush();
  expect(first).not.toHaveBeenCalledWith(expect.objectContaining({ status: "ready" }));
  expect(second).not.toHaveBeenCalledWith(expect.objectContaining({ status: "ready" }));
  expect(scheduledRequest).toHaveBeenCalledTimes(1);
});

it("drops queued offscreen files and never publishes a cancelled generation into a replacement", async () => {
  const { queue, pending, scheduledRequest } = harness();
  const leave = queue.subscribe(file(1), vi.fn());
  const leaveQueued = queue.subscribe(file(2), vi.fn());
  await flush();
  leaveQueued();
  leave();
  const replacement = vi.fn();
  queue.subscribe(file(1), replacement);
  pending[0].resolve(result(1));
  await flush();
  expect(scheduledRequest).toHaveBeenCalledTimes(2);
  expect(scheduledRequest.mock.calls[1][1]).toEqual({ file_id: 1 });
  expect(replacement).not.toHaveBeenCalledWith(expect.objectContaining({ status: "ready" }));
  pending[1].resolve(result(1));
  await flush();
  expect(replacement).toHaveBeenLastCalledWith({ status: "ready", value: result(1) });
});

it("reuses bounded cache entries, expires them, and separates changed source records", async () => {
  const { queue, pending, scheduledRequest } = harness();
  for (const id of [1, 2, 3]) {
    const leave = queue.subscribe(file(id), vi.fn());
    await flush();
    pending[pending.length - 1].resolve(result(id));
    await Promise.resolve(); await Promise.resolve();
    leave();
  }
  const cached = vi.fn();
  const leaveCached = queue.subscribe(file(3), cached);
  expect(cached).toHaveBeenLastCalledWith({ status: "ready", value: result(3) });
  leaveCached();
  const evicted = queue.subscribe(file(1), vi.fn());
  await flush();
  expect(scheduledRequest).toHaveBeenCalledTimes(4);
  evicted(); pending[3].reject(new Error("cancelled")); await flush();
  await vi.advanceTimersByTimeAsync(101);
  const expired = queue.subscribe(file(3), vi.fn());
  await flush();
  expect(scheduledRequest).toHaveBeenCalledTimes(5);
  expired(); pending[4].reject(new Error("cancelled")); await flush();
  queue.subscribe({ ...file(3), sizeBytes: 99 }, vi.fn());
  await flush();
  expect(scheduledRequest).toHaveBeenCalledTimes(6);
});

it.each([
  { ...result(1), fileId: 2 }, { ...result(1), peaks: [NaN] }, { ...result(1), peaks: [-1] },
  { ...result(1), peaks: Array(97).fill(.2) }, { ...result(1), sourceIdentity: "wrong" },
])("rejects malformed or cross-file waveforms", async (value) => {
  const { queue, pending } = harness();
  const values: ThumbnailState[] = [];
  queue.subscribe(file(1), (state) => values.push(state));
  await flush(); pending[0].resolve(value); await flush();
  expect(values.at(-1)?.status).toBe("error");
});

it("keeps source errors local and continues with the next visible file", async () => {
  const { queue, pending, scheduledRequest } = harness();
  const first = vi.fn(); queue.subscribe(file(1), first); queue.subscribe(file(2), vi.fn());
  await flush(); pending[0].reject(new Error("source offline")); await flush();
  expect(first).toHaveBeenLastCalledWith({ status: "error", error: "source offline" });
  expect(scheduledRequest).toHaveBeenCalledTimes(2);
});

it("does not send a cancellation RPC for an already loaded thumbnail", async () => {
  const { queue, pending } = harness();
  const leave = queue.subscribe(file(1), vi.fn());
  await flush(); pending[0].resolve(result(1)); await flush();
  leave();
  expect(pending[0].cancel).not.toHaveBeenCalled();
});

it.each([false, true])("revalidates expired live entries for a new subscriber, including error=%s", async (failed) => {
  const { queue, pending, scheduledRequest } = harness();
  const first = vi.fn();
  queue.subscribe(file(1), first);
  await flush();
  if (failed) pending[0].reject(new Error("offline")); else pending[0].resolve(result(1));
  await flush();
  await vi.advanceTimersByTimeAsync(101);
  const second = vi.fn();
  queue.subscribe(file(1), second);
  expect(second).toHaveBeenLastCalledWith({ status: "pending" });
  await flush();
  expect(scheduledRequest).toHaveBeenCalledTimes(2);
  const updated = { ...result(1), sourceIdentity: "b".repeat(64), peaks: [.9, .1] };
  pending[1].resolve(updated); await flush();
  expect(first).toHaveBeenLastCalledWith({ status: "ready", value: updated });
  expect(second).toHaveBeenLastCalledWith({ status: "ready", value: updated });
});

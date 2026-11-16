import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { installStudioCloseGuard } from "./studio-close-guard";

const native = vi.hoisted(() => ({ handler: null as null | ((event: { preventDefault(): void }) => Promise<void>), destroy: vi.fn(), unlisten: vi.fn(), register: vi.fn(), enabled: true }));
vi.mock("@tauri-apps/api/core", () => ({ isTauri: () => native.enabled }));
vi.mock("@tauri-apps/api/window", () => ({ getCurrentWindow: () => ({
  onCloseRequested: native.register, destroy: native.destroy,
}) }));
beforeEach(() => { native.register.mockImplementation(async (handler) => { native.handler = handler; return native.unlisten; }); });
afterEach(() => { vi.useRealTimers(); vi.resetAllMocks(); native.enabled = true; });

it("prevents native close immediately and waits for saving before destroy", async () => {
  let finish!: () => void;
  const save = vi.fn(() => new Promise<void>((resolve) => { finish = resolve; }));
  const guard = installStudioCloseGuard({ save, onBusy: vi.fn(), onError: vi.fn() });
  await Promise.resolve();
  const preventDefault = vi.fn();
  const closing = native.handler!({ preventDefault });
  expect(preventDefault).toHaveBeenCalledOnce();
  expect(native.destroy).not.toHaveBeenCalled();
  await native.handler!({ preventDefault });
  expect(save).toHaveBeenCalledOnce();
  finish();
  await closing;
  expect(native.destroy).toHaveBeenCalledOnce();
  guard.dispose();
  expect(native.unlisten).toHaveBeenCalledOnce();
});

it("save failure keeps the window and permits an explicit successful retry", async () => {
  const onError = vi.fn();
  const save = vi.fn().mockRejectedValueOnce(new Error("disk full")).mockResolvedValue(undefined);
  const guard = installStudioCloseGuard({ save, onBusy: vi.fn(), onError });
  await Promise.resolve();
  await native.handler!({ preventDefault: vi.fn() });
  expect(onError).toHaveBeenCalledWith(expect.stringContaining("disk full"));
  expect(native.destroy).not.toHaveBeenCalled();
  await guard.retry();
  expect(native.destroy).toHaveBeenCalledOnce();
  guard.dispose();
});

it("bounds stalled saves and never destroys from a late completion", async () => {
  vi.useFakeTimers();
  let finish!: () => void;
  const save = vi.fn().mockImplementationOnce(() => new Promise<void>((resolve) => { finish = resolve; })).mockResolvedValue(undefined);
  const onError = vi.fn();
  const guard = installStudioCloseGuard({ save, onBusy: vi.fn(), onError, timeoutMs: 100 });
  await Promise.resolve();
  const closing = native.handler!({ preventDefault: vi.fn() });
  await vi.advanceTimersByTimeAsync(100);
  await closing;
  expect(onError).toHaveBeenCalled();
  finish();
  await Promise.resolve();
  expect(native.destroy).not.toHaveBeenCalled();
  await guard.retry();
  expect(native.destroy).toHaveBeenCalledOnce();
  guard.dispose();
});

it("destroy failure is retryable and disposal prevents late destruction", async () => {
  native.destroy.mockRejectedValueOnce(new Error("denied")).mockResolvedValue(undefined);
  const onError = vi.fn();
  const guard = installStudioCloseGuard({ save: async () => {}, onBusy: vi.fn(), onError });
  await Promise.resolve();
  await native.handler!({ preventDefault: vi.fn() });
  expect(onError).toHaveBeenCalledWith(expect.stringContaining("denied"));
  await guard.retry();
  expect(native.destroy).toHaveBeenCalledTimes(2);
  guard.dispose();
});

it("cleans up a listener that finishes registration after disposal", async () => {
  const guard = installStudioCloseGuard({ save: vi.fn(), onBusy: vi.fn(), onError: vi.fn() });
  guard.dispose();
  await Promise.resolve();
  await Promise.resolve();
  expect(native.unlisten).toHaveBeenCalledOnce();
});

it("registration timeout stays unready and cleans up the late listener", async () => {
  vi.useFakeTimers();
  let finish!: (stop: () => void) => void;
  native.register.mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
  const onError = vi.fn();
  const onReady = vi.fn();
  const guard = installStudioCloseGuard({ save: vi.fn(), onBusy: vi.fn(), onError, onReady, timeoutMs: 100 });
  await vi.advanceTimersByTimeAsync(100);
  expect(onError).toHaveBeenCalled();
  expect(onReady).not.toHaveBeenCalled();
  finish(native.unlisten);
  await vi.advanceTimersByTimeAsync(0);
  expect(native.unlisten).toHaveBeenCalledOnce();
  await guard.retry();
  expect(onReady).toHaveBeenCalledOnce();
  guard.dispose();
});

it("unmounting while saving prevents late destruction", async () => {
  let finish!: () => void;
  const guard = installStudioCloseGuard({ save: () => new Promise<void>((resolve) => { finish = resolve; }), onBusy: vi.fn(), onError: vi.fn() });
  await Promise.resolve();
  const closing = native.handler!({ preventDefault: vi.fn() });
  guard.dispose();
  finish();
  await closing;
  expect(native.destroy).not.toHaveBeenCalled();
});

import { fireEvent } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { NativeTransfers } from "./native-transfer";

const notStarted = { status: "not_started", effect: 0 };
const dropped = { status: "dropped", effect: 1 };
type Invoke = (method: string, params: Record<string, any>) => Promise<unknown>;
const deferred = () => {
  let resolve!: (value: unknown) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise((accept, fail) => { resolve = accept; reject = fail; });
  return { promise, resolve, reject };
};
const issuedInvoke = (handler: Invoke) => vi.fn<Invoke>((method, params) => method === "create_transfer_intent" ? Promise.resolve({ id: crypto.randomUUID() }) : handler(method, params));

afterEach(() => vi.useRealTimers());

describe("native transfer intent lifetime", () => {
  it("uses a native-issued identity with no client wall-clock deadline", async () => {
    const native = deferred();
    const invoke = issuedInvoke((method) => method === "transfer_files" ? native.promise : Promise.resolve());
    const transfers = new NativeTransfers(invoke, window);
    const pending = transfers.transfer("transfer_files", { fileIds: [1], clipboard: false });
    await Promise.resolve();
    expect(invoke.mock.calls[0]).toEqual(["create_transfer_intent", {}]);
    const intent = invoke.mock.calls[1][1].dragIntent;
    expect(Object.keys(intent)).toEqual(["id"]);
    expect(intent.id).toMatch(/^[0-9a-f-]{36}$/);
    fireEvent.pointerUp(window, { button: 0 }); fireEvent.mouseUp(window, { button: 0 });
    expect(invoke).toHaveBeenCalledTimes(3);
    expect(invoke).toHaveBeenLastCalledWith("cancel_transfer_intent", { intent });
    native.resolve(notStarted);
    await expect(pending).resolves.toEqual(notStarted);
    fireEvent.blur(window);
    expect(invoke).toHaveBeenCalledTimes(3);
  });

  it.each(["pointerdown", "mousedown", "blur", "pagehide"])("revokes a queued drag on %s", async (name) => {
    const native = deferred();
    const invoke = issuedInvoke((method) => method === "transfer_clip" ? native.promise : Promise.resolve());
    const transfers = new NativeTransfers(invoke, window);
    const pending = transfers.transfer("transfer_clip", { token: "clip", clipboard: false });
    await Promise.resolve();
    window.dispatchEvent(new Event(name));
    expect(invoke).toHaveBeenLastCalledWith("cancel_transfer_intent", { intent: invoke.mock.calls[1][1].dragIntent });
    await expect(transfers.transfer("transfer_clip", { token: "next", clipboard: false })).resolves.toEqual(notStarted);
    native.resolve(notStarted);
    await pending;
  });

  it("never submits a transfer if release arrives while native issuance is delayed", async () => {
    const issuing = deferred();
    const invoke = vi.fn<Invoke>((method) => method === "create_transfer_intent" ? issuing.promise : Promise.resolve());
    const transfers = new NativeTransfers(invoke, window);
    const pending = transfers.transfer("transfer_clip", { token: "clip", clipboard: false });
    fireEvent.pointerUp(window);
    const intent = { id: crypto.randomUUID() };
    issuing.resolve(intent);
    await expect(pending).resolves.toEqual(notStarted);
    expect(invoke.mock.calls.map(([method]) => method)).toEqual(["create_transfer_intent", "cancel_transfer_intent"]);
  });

  it("times out pending issuance without submitting stale file paths", async () => {
    vi.useFakeTimers();
    const issuing = deferred();
    const invoke = vi.fn<Invoke>((method) => method === "create_transfer_intent" ? issuing.promise : Promise.resolve());
    const transfers = new NativeTransfers(invoke, window);
    const pending = transfers.transfer("transfer_clip", { token: "clip", clipboard: false });
    await vi.advanceTimersByTimeAsync(2000);
    issuing.resolve({ id: crypto.randomUUID() });
    await expect(pending).resolves.toEqual(notStarted);
    expect(invoke.mock.calls.some(([method]) => method === "transfer_clip")).toBe(false);
  });

  it("a completed operation cannot cancel another component's newer drag", async () => {
    const later = deferred();
    let transferCount = 0;
    const invoke = issuedInvoke((method) => method === "transfer_clip" ? (++transferCount === 1 ? Promise.resolve(dropped) : later.promise) : Promise.resolve());
    const transfers = new NativeTransfers(invoke, window);
    const first = transfers.transfer("transfer_clip", { token: "first", clipboard: false });
    await first;
    const second = transfers.transfer("transfer_clip", { token: "second", clipboard: false });
    await Promise.resolve();
    first.cancelBeforeStart!();
    expect(invoke.mock.calls.some(([method]) => method === "cancel_transfer_intent")).toBe(false);
    second.cancelBeforeStart!();
    expect(invoke).toHaveBeenLastCalledWith("cancel_transfer_intent", { intent: invoke.mock.calls[3][1].dragIntent });
    later.resolve(notStarted);
    await second;
  });

  it("does not rewrite a confirmed drop when the start deadline expires", async () => {
    vi.useFakeTimers();
    const native = deferred();
    const invoke = issuedInvoke((method) => method === "transfer_files" ? native.promise : Promise.resolve());
    const transfers = new NativeTransfers(invoke, window);
    const pending = transfers.transfer("transfer_files", { fileIds: [1], clipboard: false });
    await Promise.resolve();
    await vi.advanceTimersByTimeAsync(2000);
    native.resolve(dropped);
    await expect(pending).resolves.toEqual(dropped);
  });

  it("keeps clipboard actions independent of mouse cancellation", async () => {
    const native = deferred();
    const invoke = vi.fn(() => native.promise);
    const transfers = new NativeTransfers(invoke, window);
    const pending = transfers.transfer("transfer_files", { fileIds: [1], clipboard: true });
    fireEvent.pointerUp(window); fireEvent.blur(window); pending.cancelBeforeStart!();
    expect(invoke).toHaveBeenCalledExactlyOnceWith("transfer_files", { fileIds: [1], clipboard: true });
    native.resolve({ status: "copied", effect: 1 });
    await pending;
  });

  it("cleans up after native failure and reports failed cancellation transport honestly", async () => {
    const native = deferred();
    const invoke = issuedInvoke((method) => method === "transfer_clip" ? native.promise : Promise.reject("IPC unavailable"));
    const transfers = new NativeTransfers(invoke, window);
    const pending = transfers.transfer("transfer_clip", { token: "clip", clipboard: false });
    await Promise.resolve();
    pending.cancelBeforeStart!();
    native.resolve(undefined);
    await expect(pending).rejects.toThrow("IPC unavailable");
    const count = invoke.mock.calls.length;
    fireEvent.pointerUp(window);
    expect(invoke).toHaveBeenCalledTimes(count);
    const invalid = new NativeTransfers(vi.fn().mockResolvedValue({ id: "invalid" }), window);
    await expect(invalid.transfer("transfer_clip", { token: "clip", clipboard: false })).rejects.toThrow("令牌无效");
  });
});

import { beforeEach, expect, it, vi } from "vitest";
import { invoke } from "@tauri-apps/api/core";
import { desktopApi } from "./backend";

vi.mock("@tauri-apps/api/core", () => ({ invoke: vi.fn(), convertFileSrc: vi.fn() }));
vi.mock("@tauri-apps/plugin-dialog", () => ({ open: vi.fn() }));

function deferred<Result>() {
  let resolve!: (value: Result) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<Result>((accept, fail) => { resolve = accept; reject = fail; });
  return { promise, resolve, reject };
}

beforeEach(() => { vi.resetAllMocks(); });

it.each(["", "column A", "../escape", "x".repeat(65), "栏", null])("rejects invalid owner %s before native reservation", (owner) => {
  expect(() => desktopApi.scheduledRequest!("search", {}, "search", owner as string)).toThrow("Invalid scheduling owner");
  expect(invoke).not.toHaveBeenCalled();
});

it("does not report a foreign cancellation receipt as the owner's successful cancellation", async () => {
  const scheduling = { scope: "search", generation: 1, owner: "column-A" };
  vi.spyOn(console, "error").mockImplementation(() => {});
  vi.mocked(invoke).mockImplementation((command) => Promise.resolve(command === "reserve_worker_request" ? scheduling : command === "cancel_worker_request" ? { ...scheduling, owner: "column-B", status: "cancelled" } : {}));
  const operation = desktopApi.scheduledRequest!("search", {}, "search", "column-A");
  await operation;
  await expect(operation.cancel()).rejects.toMatchObject({ code: "request_owner_mismatch" });
});

it("carries a column owner through reservation, business submission and cancellation", async () => {
  const scheduling = { scope: "search", generation: 1, owner: "column-A_epoch-1" };
  vi.mocked(invoke).mockImplementation((command) => Promise.resolve(command === "reserve_worker_request" ? scheduling : command === "cancel_worker_request" ? { ...scheduling, status: "cancelled" } : {}));
  const operation = desktopApi.scheduledRequest!("search", { query: "door" }, "search", scheduling.owner);
  await operation;
  expect(invoke).toHaveBeenCalledWith("reserve_worker_request", { scope: "search", owner: scheduling.owner });
  expect(invoke).toHaveBeenCalledWith("worker_request", { method: "search", params: { query: "door" }, scheduling });
  await expect(operation.cancel()).resolves.toEqual({ ...scheduling, status: "cancelled" });
  expect(invoke).toHaveBeenLastCalledWith("cancel_worker_request", { scheduling });
});

it.each([undefined, "column-B"])("rejects a reservation with mismatched owner %s without submitting or cancelling foreign work", async (owner) => {
  vi.mocked(invoke).mockResolvedValue({ scope: "search", generation: 1, ...(owner ? { owner } : {}) });
  const operation = desktopApi.scheduledRequest!("search", {}, "search", "column-A");
  await expect(operation).rejects.toMatchObject({ code: "request_owner_mismatch" });
  expect(vi.mocked(invoke).mock.calls.map(([method]) => method)).toEqual(["reserve_worker_request"]);
});

it("reserves a native generation before submitting a top-level scheduling envelope", async () => {
  const reserve = deferred<unknown>();
  vi.mocked(invoke).mockImplementation((command) => command === "reserve_worker_request" ? reserve.promise : Promise.resolve({ results: [] }));
  expect(desktopApi.scheduledRequest).toBeTypeOf("function");
  const operation = desktopApi.scheduledRequest!("search", { query: "door" }, "search");
  expect(operation.cancel).toBeTypeOf("function");
  expect(invoke).toHaveBeenCalledExactlyOnceWith("reserve_worker_request", { scope: "search" });
  const scheduling = { scope: "search", generation: 41 };
  reserve.resolve(scheduling);
  await expect(operation).resolves.toEqual({ results: [] });
  expect(invoke).toHaveBeenLastCalledWith("worker_request", { method: "search", params: { query: "door" }, scheduling });
});

it("cancels during reservation without submitting business work and records the late token", async () => {
  const reserve = deferred<unknown>();
  const scheduling = { scope: "preview", generation: 12 };
  const receipt = { ...scheduling, status: "not_found" };
  vi.mocked(invoke).mockImplementation((command) => command === "reserve_worker_request" ? reserve.promise : Promise.resolve(receipt));
  expect(desktopApi.scheduledRequest).toBeTypeOf("function");
  const operation = desktopApi.scheduledRequest!("preview", { file_id: 7 }, "preview");
  const result = expect(operation).rejects.toMatchObject({ code: "request_cancelled" });
  const cancellation = operation.cancel();
  expect(operation.cancel()).toBe(cancellation);
  expect(invoke).toHaveBeenCalledTimes(1);
  reserve.resolve(scheduling);
  await result;
  await expect(cancellation).resolves.toEqual(receipt);
  expect(vi.mocked(invoke).mock.calls.map(([command]) => command)).toEqual(["reserve_worker_request", "cancel_worker_request"]);
  expect(invoke).toHaveBeenLastCalledWith("cancel_worker_request", { scheduling });
});

it.each(["cancelled", "requested", "committed", "not_found"])("returns the actual %s receipt without rewriting a late committed response", async (status) => {
  const business = deferred<unknown>();
  const scheduling = { scope: "batch", generation: 9 };
  vi.mocked(invoke).mockImplementation((command) => command === "reserve_worker_request" ? Promise.resolve(scheduling) : command === "worker_request" ? business.promise : Promise.resolve({ ...scheduling, status }));
  expect(desktopApi.scheduledRequest).toBeTypeOf("function");
  const operation = desktopApi.scheduledRequest!("search", { query: "wind" }, "batch");
  await vi.waitFor(() => expect(invoke).toHaveBeenCalledWith("worker_request", expect.anything()));
  await expect(operation.cancel()).resolves.toEqual({ ...scheduling, status });
  business.resolve({ sessionId: "committed" });
  await expect(operation).resolves.toEqual({ sessionId: "committed" });
});

it("only cancels the operation's own token even after newer same-scope and other-scope reservations", async () => {
  let generation = 0;
  vi.mocked(invoke).mockImplementation((command, args) => {
    const params = args as Record<string, unknown>;
    return Promise.resolve(command === "reserve_worker_request" ? { scope: params.scope, generation: ++generation } : command === "cancel_worker_request" ? { ...(params.scheduling as object), status: "not_found" } : {});
  });
  expect(desktopApi.scheduledRequest).toBeTypeOf("function");
  const older = desktopApi.scheduledRequest!("search", {}, "search");
  const newer = desktopApi.scheduledRequest!("search", {}, "search");
  const preview = desktopApi.scheduledRequest!("preview", { file_id: 7 }, "preview");
  await Promise.all([older, newer, preview]);
  await older.cancel();
  expect(vi.mocked(invoke).mock.calls.filter(([command]) => command === "cancel_worker_request")).toEqual([["cancel_worker_request", { scheduling: { scope: "search", generation: 1 } }]]);
});

it("preserves structured cancellation errors for scheduled and legacy requests", async () => {
  const reason = { code: "request_cancelled", message: "arbitrary localized text" };
  vi.mocked(invoke).mockImplementation((command) => command === "reserve_worker_request" ? Promise.resolve({ scope: "search", generation: 1 }) : Promise.reject(reason));
  await expect(desktopApi.request!("search", {})).rejects.toMatchObject(reason);
  expect(desktopApi.scheduledRequest).toBeTypeOf("function");
  await expect(desktopApi.scheduledRequest!("search", {}, "search")).rejects.toMatchObject(reason);
});

it("observes ignored cancel IPC failures and also returns their structured rejection to callers", async () => {
  const reserve = deferred<unknown>();
  const reason = { code: "transport", message: "cancel IPC unavailable" };
  const logged = vi.spyOn(console, "error").mockImplementation(() => {});
  vi.mocked(invoke).mockImplementation((command) => command === "reserve_worker_request" ? reserve.promise : Promise.reject(reason));
  expect(desktopApi.scheduledRequest).toBeTypeOf("function");
  const operation = desktopApi.scheduledRequest!("search", {}, "search");
  const result = expect(operation).rejects.toMatchObject({ code: "request_cancelled" });
  const cancellation = operation.cancel();
  reserve.resolve({ scope: "search", generation: 2 });
  await result;
  await vi.waitFor(() => expect(logged).toHaveBeenCalledWith(expect.stringContaining("cancellation"), expect.objectContaining(reason)));
  await expect(cancellation).rejects.toMatchObject(reason);
  logged.mockRestore();
});

it("does not submit business work after reservation failure", async () => {
  vi.mocked(invoke).mockRejectedValue({ code: "reservation", message: "no token" });
  expect(desktopApi.scheduledRequest).toBeTypeOf("function");
  await expect(desktopApi.scheduledRequest!("search", {}, "search")).rejects.toMatchObject({ code: "reservation" });
  expect(invoke).toHaveBeenCalledTimes(1);
});

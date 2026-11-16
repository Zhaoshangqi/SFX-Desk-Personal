import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { DesktopApi } from "./lib/backend";
import { createStatusController, type IndexJob } from "./status-controller";

function deferred() {
  let resolve!: (value: unknown) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<unknown>((accept, fail) => { resolve = accept; reject = fail; });
  return { promise, resolve, reject };
}

function harness() {
  const publish = { libraries: vi.fn(), jobs: vi.fn(), health: vi.fn(), facets: vi.fn(), error: vi.fn(), refresh: vi.fn() };
  const request = vi.fn().mockResolvedValue([]);
  const listLibraries = vi.fn().mockResolvedValue([]);
  const controller = createStatusController({ request, listLibraries } as unknown as DesktopApi, () => true, publish);
  return { publish, request, listLibraries, controller };
}

async function settle() { await vi.advanceTimersByTimeAsync(0); }

function job(state = "indexing"): IndexJob {
  return {
    id: "scan", state, total: 10, completed: 0, failed: 0, current_path: "", error: "",
    library_name: "Fixtures", library_root: "E:\\fixtures",
    progress: {
      version: 1, runId: "run-1", stage: "metadata", discovered: 10, discoveryComplete: true,
      metadata: { total: 10, processed: 0, extracted: 0, empty: 0, unsupported: 0, failed: 0, reused: 0, description: 0, keywords: 0 },
      vectors: { total: 10, processed: 0, written: 0, reused: 0, failed: 0 },
      ucs: { total: 10, processed: 0, written: 0, reused: 0, failed: 0 },
      recentErrors: [], updatedAt: "2026-09-10T00:00:00Z",
    },
  };
}

describe("bounded status controller", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); });

  it("does not reload libraries or facets for unchanged jobs, timestamps, discovery or reused work", async () => {
    const current = harness();
    const entry = job();
    current.request.mockImplementation((method: string) => Promise.resolve(method === "jobs" ? [structuredClone(entry)] : []));
    await settle();
    entry.progress!.updatedAt = "later";
    entry.progress!.discovered = 20;
    entry.progress!.metadata.processed = entry.progress!.metadata.reused = 5;
    entry.progress!.vectors.processed = entry.progress!.vectors.reused = 5;
    await vi.advanceTimersByTimeAsync(9000);
    expect(current.listLibraries).toHaveBeenCalledTimes(1);
    expect(current.publish.facets).toHaveBeenCalledTimes(1);
    expect(current.publish.jobs).toHaveBeenCalledTimes(4);
    current.controller.dispose();
  });

  it.each(["metadata", "vectors", "ucs"] as const)("refreshes once for committed %s work without waiting for job completion", async (stage) => {
    const current = harness();
    const entry = job();
    current.request.mockImplementation((method: string) => Promise.resolve(method === "jobs" ? [structuredClone(entry)] : []));
    await settle();
    if (stage === "metadata") { entry.progress!.metadata.extracted = 2; entry.progress!.metadata.processed = 2; }
    else entry.progress![stage].written = 2;
    await vi.advanceTimersByTimeAsync(3000);
    expect(current.listLibraries).toHaveBeenCalledTimes(2);
    expect(current.publish.facets).toHaveBeenCalledTimes(2);
    expect(current.publish.refresh).toHaveBeenLastCalledWith({ state: "ready", jobIds: [entry.id] });
    await vi.advanceTimersByTimeAsync(6000);
    expect(current.publish.facets).toHaveBeenCalledTimes(2);
    current.controller.dispose();
  });

  it.each(["completed", "paused", "cancelled", "failed"])("refreshes newly %s jobs once, not on every poll", async (state) => {
    const current = harness();
    let entry = job();
    current.request.mockImplementation((method: string) => Promise.resolve(method === "jobs" ? [entry] : []));
    await settle();
    entry = { ...entry, state };
    await vi.advanceTimersByTimeAsync(3000);
    expect(current.publish.facets).toHaveBeenCalledTimes(2);
    await vi.advanceTimersByTimeAsync(6000);
    expect(current.publish.facets).toHaveBeenCalledTimes(2);
    current.controller.dispose();
  });

  it("does not report refreshed completion before the owned facets have been published", async () => {
    const current = harness();
    await settle();
    const held = deferred();
    const completed = job("completed");
    current.request.mockImplementation((method: string) => method === "facets" ? held.promise : Promise.resolve(method === "jobs" ? [completed] : []));
    await vi.advanceTimersByTimeAsync(3000);
    expect(current.publish.refresh).toHaveBeenLastCalledWith({ state: "refreshing", jobIds: ["scan"] });
    const calls = current.request.mock.calls.length;
    await vi.advanceTimersByTimeAsync(15000);
    expect(current.request).toHaveBeenCalledTimes(calls);
    held.resolve([]);
    await settle();
    expect(current.publish.refresh).toHaveBeenLastCalledWith({ state: "ready", jobIds: ["scan"] });
    expect(current.publish.facets.mock.invocationCallOrder.at(-1)).toBeLessThan(current.publish.refresh.mock.invocationCallOrder.at(-1)!);
    current.controller.dispose();
  });

  it("initial completed legacy jobs get initial facets without fabricated stage progress", async () => {
    const current = harness();
    const entry = job("completed");
    delete entry.progress;
    current.request.mockImplementation((method: string) => Promise.resolve(method === "jobs" ? [entry] : []));
    await settle();
    expect(current.publish.jobs).toHaveBeenLastCalledWith([entry]);
    expect(current.publish.refresh).toHaveBeenLastCalledWith({ state: "ready", jobIds: ["scan"] });
    await vi.advanceTimersByTimeAsync(6000);
    expect(current.publish.facets).toHaveBeenCalledTimes(1);
    current.controller.dispose();
  });

  it("keeps dirty job IDs after a refresh fails and retries without another job change", async () => {
    const current = harness();
    await settle();
    let fails = true;
    current.request.mockImplementation((method: string) => method === "facets" && fails ? Promise.reject(new Error("facets offline")) : Promise.resolve(method === "jobs" ? [job("completed")] : []));
    await vi.advanceTimersByTimeAsync(3000);
    expect(current.publish.refresh).toHaveBeenLastCalledWith({ state: "failed", jobIds: ["scan"], error: "facets offline" });
    expect(current.publish.error).toHaveBeenCalledWith(new Error("facets offline"));
    fails = false;
    await vi.advanceTimersByTimeAsync(3000);
    expect(current.publish.refresh).toHaveBeenLastCalledWith({ state: "ready", jobIds: ["scan"] });
    expect(current.publish.facets).toHaveBeenCalledTimes(2);
    current.controller.dispose();
  });

  it("reports health poll failures without falsely marking clean facets dirty", async () => {
    const current = harness();
    await settle();
    current.request.mockImplementation((method: string) => method === "health" ? Promise.reject(new Error("health offline")) : Promise.resolve([]));
    await vi.advanceTimersByTimeAsync(3000);
    expect(current.publish.error).toHaveBeenCalledWith(new Error("health offline"));
    expect(current.publish.facets).toHaveBeenCalledTimes(1);
    current.controller.dispose();
  });

  it("distinguishes a retry run with the same job ID and terminal counters", async () => {
    const current = harness();
    const entry = job("completed");
    current.request.mockImplementation((method: string) => Promise.resolve(method === "jobs" ? [structuredClone(entry)] : []));
    await settle();
    entry.progress!.runId = "run-2";
    await vi.advanceTimersByTimeAsync(3000);
    expect(current.publish.facets).toHaveBeenCalledTimes(2);
    current.controller.dispose();
  });

  it("uses committed catalog revisions rather than changing processing counters when provided", async () => {
    const current = harness();
    const entry = job();
    entry.progress!.catalogRevision = 0;
    current.request.mockImplementation((method: string) => Promise.resolve(method === "jobs" ? [structuredClone(entry)] : []));
    await settle();
    entry.progress!.metadata.processed = 3;
    entry.progress!.metadata.extracted = 3;
    entry.progress!.updatedAt = "later";
    entry.progress!.currentPath = "E:\\fixture\\live.wav";
    await vi.advanceTimersByTimeAsync(3000);
    expect(current.publish.facets).toHaveBeenCalledTimes(1);
    entry.progress!.catalogRevision = 1;
    await vi.advanceTimersByTimeAsync(3000);
    expect(current.publish.facets).toHaveBeenCalledTimes(2);
    await vi.advanceTimersByTimeAsync(6000);
    expect(current.publish.facets).toHaveBeenCalledTimes(2);
    current.controller.dispose();
  });

  it("keeps earlier completed jobs confirmed when another job publishes facets", async () => {
    const current = harness();
    const entries = [job("completed")];
    current.request.mockImplementation((method: string) => Promise.resolve(method === "jobs" ? structuredClone(entries) : []));
    await settle();
    entries.push({ ...job("completed"), id: "second" });
    await vi.advanceTimersByTimeAsync(3000);
    expect(current.publish.refresh).toHaveBeenLastCalledWith({ state: "ready", jobIds: ["scan", "second"] });
    current.controller.dispose();
  });

  it("coalesces repeated explicit refreshes into one next cycle even when a poll rejects", async () => {
    const current = harness();
    await settle();
    const held = deferred();
    current.request.mockImplementationOnce(() => held.promise);
    await vi.advanceTimersByTimeAsync(3000);
    const queued = Array.from({ length: 100 }, () => current.controller.refresh());
    expect(new Set(queued).size).toBe(1);
    expect(current.listLibraries).toHaveBeenCalledTimes(1);
    expect(vi.getTimerCount()).toBe(0);
    held.reject(new Error("obsolete poll failure"));
    await Promise.all(queued);
    expect(current.publish.error).not.toHaveBeenCalled();
    expect(current.listLibraries).toHaveBeenCalledTimes(2);
    expect(current.publish.facets).toHaveBeenCalledTimes(2);
    expect(vi.getTimerCount()).toBe(1);
    current.controller.dispose();
    expect(vi.getTimerCount()).toBe(0);
  });

  it("does not run a queued explicit refresh after disposal", async () => {
    const current = harness();
    await settle();
    const held = deferred();
    current.request.mockImplementationOnce(() => held.promise);
    await vi.advanceTimersByTimeAsync(3000);
    const queued = current.controller.refresh();
    const calls = current.request.mock.calls.length;
    current.controller.dispose();
    held.resolve([]);
    await queued;
    expect(current.request).toHaveBeenCalledTimes(calls);
    expect(current.listLibraries).toHaveBeenCalledTimes(1);
    expect(vi.getTimerCount()).toBe(0);
  });

  it.each(["jobs", "health", "facets"] as const)("a newer explicit refresh suppresses stale %s publication", async (stage) => {
    const current = harness();
    await settle();
    const held = deferred();
    current.request.mockImplementation((method: string) => method === stage ? held.promise : Promise.resolve([]));
    const older = current.controller.refresh();
    await settle();
    expect(current.request.mock.calls.at(-1)).toEqual([stage]);
    current.request.mockResolvedValue([]);
    const newer = current.controller.refresh();
    held.resolve(["obsolete"]);
    await older;
    await newer;
    expect(current.publish[stage]).not.toHaveBeenCalledWith(["obsolete"]);
    expect(vi.getTimerCount()).toBe(1);
    current.controller.dispose();
  });

  it("observes a queued refresh rejection and continues polling without a rejection loop", async () => {
    const current = harness();
    await settle();
    const held = deferred();
    current.request.mockImplementationOnce(() => held.promise);
    await vi.advanceTimersByTimeAsync(3000);
    current.listLibraries.mockRejectedValueOnce(new Error("current refresh failure"));
    const queued = current.controller.refresh();
    const rejection = expect(queued).rejects.toThrow("current refresh failure");
    held.resolve([]);
    await rejection;
    expect(vi.getTimerCount()).toBe(1);
    await vi.advanceTimersByTimeAsync(3000);
    expect(current.publish.libraries).toHaveBeenCalledTimes(2);
    expect(vi.getTimerCount()).toBe(1);
    current.controller.dispose();
  });

  it("retains pending facets across failed retries until an owned publication succeeds", async () => {
    const current = harness();
    current.request.mockImplementation((method: string) => method === "facets" ? Promise.reject(new Error("facets unavailable")) : Promise.resolve([]));
    await settle();
    expect(current.publish.error).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(6000);
    expect(current.publish.error).toHaveBeenCalledTimes(3);
    expect(current.publish.facets).not.toHaveBeenCalled();
    expect(vi.getTimerCount()).toBe(1);
    current.request.mockResolvedValue([]);
    await vi.advanceTimersByTimeAsync(3000);
    expect(current.publish.facets).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(9000);
    expect(current.publish.facets).toHaveBeenCalledTimes(1);
    current.controller.dispose();
  });

  it("a superseded facet completion cannot clear a newer refresh's pending facets", async () => {
    const current = harness();
    await settle();
    const held = deferred();
    current.request.mockImplementation((method: string) => method === "facets" ? held.promise : Promise.resolve([]));
    const older = current.controller.refresh();
    await settle();
    expect(current.request.mock.calls.at(-1)).toEqual(["facets"]);
    current.listLibraries.mockRejectedValueOnce(new Error("newer refresh unavailable"));
    const newer = current.controller.refresh();
    const rejection = expect(newer).rejects.toThrow("newer refresh unavailable");
    held.resolve(["obsolete"]);
    await older;
    await rejection;
    current.request.mockResolvedValue(["current"]);
    await vi.advanceTimersByTimeAsync(3000);
    expect(current.publish.facets).toHaveBeenLastCalledWith(["current"]);
    expect(current.publish.facets).not.toHaveBeenCalledWith(["obsolete"]);
    await vi.advanceTimersByTimeAsync(9000);
    expect(current.publish.facets).toHaveBeenCalledTimes(2);
    current.controller.dispose();
  });
});

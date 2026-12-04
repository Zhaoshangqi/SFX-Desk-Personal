import { StrictMode } from "react";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import type { AudioFileRecord, Facets, Health, LibraryRecord, SearchResponse } from "./contracts";
import type { DesktopApi } from "./lib/backend";
import { emptyOrganization } from "./organization-model";

type StatusStage = "libraries" | "jobs" | "health" | "facets";

function deferred() {
  let resolve!: (value: unknown) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<unknown>((accept, fail) => { resolve = accept; reject = fail; });
  return { promise, resolve, reject, used: false };
}

const library: LibraryRecord = { id: "status", name: "Status fixtures", rootPath: "E:\\fixtures", status: "ready", fileCount: 10, failedCount: 0 };
const health: Health = { files: 10, vectors: 9, dataRoot: "E:\\data", modelRoot: "E:\\models", freeBytes: 1000 };
const facets: Facets = { categories: [{ catid: "DOORMetl", category: "DOORS", subcategory: "METAL", count: 10 }], history: [] };
const file: AudioFileRecord = { id: 1, libraryId: library.id, path: "E:\\fixtures\\status.wav", fileName: "status.wav", parentPath: "E:\\fixtures", extension: "wav", sizeBytes: 100, score: 1 };
const response: SearchResponse = { results: [file], sessionId: "status-browse", total: 1, hasMore: false, elapsedMs: 1, totalIsExact: true, warning: null };

function harness(legacy = false) {
  const values: Record<StatusStage, unknown> = { libraries: [library], jobs: [], health, facets };
  const holds = new Map<StatusStage, ReturnType<typeof deferred>[]>();
  const calls: StatusStage[] = [];
  let inFlight = 0;
  let maximumInFlight = 0;
  const status = async (stage: StatusStage) => {
    calls.push(stage);
    inFlight++;
    maximumInFlight = Math.max(maximumInFlight, inFlight);
    try {
      const held = holds.get(stage)?.shift();
      if (held) { held.used = true; return await held.promise; }
      return values[stage];
    } finally { inFlight--; }
  };
  const request = vi.fn((method: string, _params?: Record<string, unknown>): Promise<unknown> => {
    if (method === "list_workspaces") return Promise.resolve({ workspaces: [], activeId: null });
    if (method === "search_result_facets") return Promise.resolve(null);
    if (method in values) return status(method as StatusStage);
    if (method === "organization") return Promise.resolve(emptyOrganization);
    if (method === "search") return Promise.resolve(response);
    if (method === "import_index") return Promise.resolve({ files: 10, vectors: 9 });
    return Promise.resolve({});
  });
  const api: DesktopApi = {
    ...(legacy ? {} : { request: request as DesktopApi["request"] }),
    listLibraries: vi.fn(() => status("libraries") as Promise<LibraryRecord[]>),
    chooseLibrary: vi.fn().mockResolvedValue("E:\\new-fixtures"),
    scanLibrary: vi.fn().mockResolvedValue({ libraryId: "new", libraryName: "New fixtures", rootPath: "E:\\new-fixtures", discoveredFiles: 3, indexedFiles: 3, failedFiles: 0 }),
    searchAudio: vi.fn().mockResolvedValue([file]),
    inspectSoundSeekerIndex: vi.fn().mockResolvedValue({ detected: false, libraries: [] }),
    toAssetUrl: (path) => path,
  };
  return {
    api, request, values, calls,
    count: (stage: StatusStage) => calls.filter((entry) => entry === stage).length,
    maximumInFlight: () => maximumInFlight,
    hold(stage: StatusStage) {
      const held = deferred();
      holds.set(stage, [...holds.get(stage) ?? [], held]);
      return held;
    },
  };
}

async function flush() { await act(async () => {}); }
async function advance(milliseconds: number) { await act(async () => { await vi.advanceTimersByTimeAsync(milliseconds); }); }
async function scan() { fireEvent.click(screen.getByRole("button", { name: "添加素材库" })); await flush(); }

describe("owned status lifecycle", () => {
  beforeEach(() => { vi.useFakeTimers(); localStorage.clear(); });
  afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks(); localStorage.clear(); });

  it("shares one initial library read between browse and status", async () => {
    const current = harness();
    render(<App api={current.api} />);
    await flush();
    expect(screen.getByRole("button", { name: "选择 status.wav" })).toBeVisible();
    expect(current.count("libraries")).toBe(1);
    expect(current.request.mock.calls.filter(([method]) => method === "search")).toEqual([["search", { query: "" }]]);
  });

  it("fetches startup health, jobs and facets exactly once", async () => {
    const current = harness();
    render(<App api={current.api} />);
    await flush();
    expect(screen.getByText("AI 向量 9 / 10")).toBeInTheDocument();
    expect(current.count("health")).toBe(1);
    expect(current.count("jobs")).toBe(1);
    expect(current.count("facets")).toBe(1);
  });

  it.each(["health", "facets"] as const)("initial browse does not wait for slow Worker %s", async (stage) => {
    const current = harness();
    const held = current.hold(stage);
    render(<App api={current.api} />);
    await flush();
    expect(held.used).toBe(true);
    expect(screen.getByRole("button", { name: "选择 status.wav" })).toBeVisible();
    await act(async () => held.reject(new Error("worker warming")));
    expect(screen.getByRole("button", { name: "选择 status.wav" })).toBeVisible();
  });

  it("does not start delayed initial browse after a user search", async () => {
    const current = harness();
    const held = current.hold("libraries");
    render(<App api={current.api} />);
    fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: "new query" } });
    fireEvent.click(screen.getByRole("button", { name: /^搜索$/ }));
    await flush();
    await act(async () => held.resolve([library]));
    expect(current.request.mock.calls.filter(([method]) => method === "search")).toHaveLength(1);
    expect(screen.getByRole("searchbox", { name: "搜索音效" })).toHaveValue("new query");
  });

  it.each(["manual supersession", "transient rejection"] as const)("fulfills initial browse once after %s without waiting for recovered jobs", async (cause) => {
    const current = harness();
    const libraries = current.hold("libraries");
    const jobs = current.hold("jobs");
    render(<App api={current.api} />);
    await flush();
    if (cause === "manual supersession") {
      await scan();
      await act(async () => libraries.resolve([library]));
    } else {
      await act(async () => libraries.reject(new Error("temporary library failure")));
      await advance(3000);
    }
    expect(jobs.used).toBe(true);
    expect(current.count("libraries")).toBe(2);
    expect(current.count("health")).toBe(0);
    expect(current.request.mock.calls.filter(([method]) => method === "search")).toEqual([["search", { query: "" }]]);
    expect(screen.getByRole("button", { name: "选择 status.wav" })).toBeVisible();
    await act(async () => jobs.resolve([]));
    await advance(9000);
    expect(current.request.mock.calls.filter(([method]) => method === "search")).toHaveLength(1);
  });

  it("keeps legacy startup browse and synchronous scan without Worker polling", async () => {
    const current = harness(true);
    render(<App api={current.api} />);
    await flush();
    expect(current.api.searchAudio).toHaveBeenCalledExactlyOnceWith("", 200);
    expect(current.count("libraries")).toBe(1);
    await advance(9000);
    expect(current.count("libraries")).toBe(1);
    await scan();
    expect(current.api.scanLibrary).toHaveBeenCalledWith("E:\\new-fixtures");
    expect(screen.getByText("2 个库 · 13 个素材")).toBeVisible();
    expect(current.request).not.toHaveBeenCalled();
  });

  it("waits three seconds after each completed cycle without periodic facets", async () => {
    const current = harness();
    render(<App api={current.api} />);
    await flush();
    const before = [...current.calls];
    const held = current.hold("health");
    await advance(2999);
    expect(current.calls).toEqual(before);
    await advance(1);
    expect(held.used).toBe(true);
    const blocked = [...current.calls];
    await advance(9000);
    expect(current.calls).toEqual(blocked);
    await act(async () => held.resolve({ ...health, files: 20 }));
    const completed = [...current.calls];
    await advance(2999);
    expect(current.calls).toEqual(completed);
    await advance(1);
    expect(current.count("jobs")).toBe(3);
    expect(current.count("facets")).toBe(1);
  });

  it("serializes manual refresh behind a poll and drops its superseded health", async () => {
    const current = harness();
    render(<App api={current.api} />);
    await flush();
    const poll = current.hold("health");
    await advance(3000);
    expect(poll.used).toBe(true);
    const manual = current.hold("health");
    current.values.libraries = [{ ...library, fileCount: 20 }];
    await scan();
    expect(manual.used).toBe(false);
    await act(async () => poll.resolve({ ...health, files: 99 }));
    expect(manual.used).toBe(true);
    expect(screen.queryByText("AI 向量 9 / 99")).not.toBeInTheDocument();
    await act(async () => manual.resolve({ ...health, files: 20 }));
    expect(screen.getByText("AI 向量 9 / 20")).toBeInTheDocument();
    expect(screen.getByText("1 个库 · 20 个素材")).toBeVisible();
    expect(current.maximumInFlight()).toBe(1);
    expect(current.count("facets")).toBe(2);
    await advance(3000);
    expect(current.count("facets")).toBe(2);
  });

  const lifecycleCases = [
    ...(["startup", "manual"] as const).flatMap((phase) => (["libraries", "jobs", "health", "facets"] as const).map((stage) => ({ phase, stage }))),
    ...(["libraries", "jobs", "health"] as const).map((stage) => ({ phase: "poll" as const, stage })),
  ];

  describe.each(["replacement", "unmount"] as const)("%s", (change) => {
    it.each(lifecycleCases)("invalidates $phase work awaiting $stage before publication or another call", async ({ phase, stage }) => {
      const previous = harness();
      const held = phase === "startup" ? previous.hold(stage) : null;
      const view = render(<App api={previous.api} />);
      await flush();
      const pending = held ?? previous.hold(stage);
      if (phase === "poll" && stage === "libraries") previous.values.jobs = [{ id: "written", state: "completed", total: 1, completed: 1, failed: 0, current_path: "", error: "" }];
      if (phase === "poll") await advance(3000);
      if (phase === "manual") await scan();
      expect(pending.used).toBe(true);
      const calls = [...previous.calls];
      const current = harness();
      current.values.health = { ...health, files: 30 };
      current.values.libraries = [{ ...library, fileCount: 30 }];
      if (change === "replacement") { view.rerender(<App api={current.api} />); await flush(); }
      else view.unmount();
      await act(async () => pending.resolve(previous.values[stage]));
      expect(previous.calls).toEqual(calls);
      if (change === "replacement") {
        expect(screen.getByText("AI 向量 9 / 30")).toBeInTheDocument();
        expect(screen.getByText("1 个库 · 30 个素材")).toBeVisible();
      }
      await advance(9000);
      expect(previous.calls).toEqual(calls);
    });
  });

  it.each(["libraries", "jobs", "health"] as const)("ignores obsolete poll rejection at %s after API replacement", async (stage) => {
    const previous = harness();
    const view = render(<App api={previous.api} />);
    await flush();
    const held = previous.hold(stage);
    if (stage === "libraries") previous.values.jobs = [{ id: "written", state: "completed", total: 1, completed: 1, failed: 0, current_path: "", error: "" }];
    await advance(3000);
    expect(held.used).toBe(true);
    const calls = [...previous.calls];
    view.rerender(<App api={harness().api} />);
    await flush();
    await act(async () => held.reject(new Error("obsolete status failure")));
    expect(screen.queryByText(/obsolete status failure/)).not.toBeInTheDocument();
    await advance(9000);
    expect(previous.calls).toEqual(calls);
  });

  it.each(["libraries", "jobs", "health", "facets"] as const)("recovers categories after startup %s rejects without a scan", async (stage) => {
    const current = harness();
    const held = current.hold(stage);
    render(<App api={current.api} />);
    await flush();
    expect(held.used).toBe(true);
    await act(async () => held.reject(new Error("temporary status failure")));
    expect(screen.getByRole("alert")).toHaveTextContent("temporary status failure");
    const before = [...current.calls];
    await advance(2999);
    expect(current.calls).toEqual(before);
    await advance(1);
    expect(current.count("libraries")).toBeGreaterThan(before.filter((entry) => entry === "libraries").length);
    expect(screen.getByText("AI 向量 9 / 10")).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "DOORMetl · METAL (10)" })).toBeInTheDocument();
    expect(current.request.mock.calls.filter(([method]) => method === "start_scan")).toHaveLength(0);
    const facetCalls = current.count("facets");
    await advance(9000);
    expect(current.count("facets")).toBe(facetCalls);
  });

  it("retries after a manual refresh rejection and measures the delay from that cycle", async () => {
    const current = harness();
    render(<App api={current.api} />);
    await flush();
    await advance(2500);
    const held = current.hold("facets");
    current.values.facets = { categories: [{ ...facets.categories[0], count: 20 }], history: [] };
    await scan();
    expect(held.used).toBe(true);
    await advance(5000);
    const blocked = [...current.calls];
    await act(async () => held.reject(new Error("manual refresh failed")));
    expect(screen.getByRole("alert")).toHaveTextContent("manual refresh failed");
    await advance(2999);
    expect(current.calls).toEqual(blocked);
    await advance(1);
    expect(current.count("jobs")).toBeGreaterThan(blocked.filter((entry) => entry === "jobs").length);
    expect(screen.getByRole("option", { name: "DOORMetl · METAL (20)" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "添加素材库" })).toBeEnabled();
    expect(current.request.mock.calls.filter(([method]) => method === "start_scan")).toHaveLength(1);
    const facetCalls = current.count("facets");
    await advance(9000);
    expect(current.count("facets")).toBe(facetCalls);
  });

  it("does not publish an obsolete shared startup rejection over a newer explicit refresh", async () => {
    const current = harness();
    const held = current.hold("libraries");
    render(<App api={current.api} />);
    await flush();
    await scan();
    await act(async () => held.reject(new Error("obsolete startup failure")));
    expect(screen.getByText("AI 向量 9 / 10")).toBeInTheDocument();
    expect(screen.queryByText(/obsolete startup failure/)).not.toBeInTheDocument();
    await advance(3000);
    expect(current.count("jobs")).toBe(2);
  });

  it("import refresh shares the controller and still forces an owned browse", async () => {
    const current = harness();
    vi.mocked(current.api.inspectSoundSeekerIndex).mockResolvedValue({
      detected: true, indexRoot: "E:\\fixtures", libraryCount: 1, discoveredCount: 10, browsableCount: 10, searchableCount: 9, readyForImport: true,
      libraries: [{ libraryId: "status", displayName: "Status fixture", sourcePath: "E:\\fixtures", discoveredCount: 10, browsableCount: 10, searchableCount: 9,
        failures: 0, embeddingSpaceId: "clap-lora-v3", encoderVersion: "fixture", vectorsComplete: true, vectorArtifactsValid: true, importState: "ready", statusMessage: "ready" }],
    });
    render(<App api={current.api} />);
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "库与索引" }));
    fireEvent.click(screen.getByRole("button", { name: "导入 SoundSeeker 索引" }));
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "导入 Status fixture" }));
    await flush();
    expect(current.calls).toEqual(["libraries", "jobs", "health", "facets", "libraries", "jobs", "health", "facets"]);
    expect(current.request.mock.calls.filter(([method]) => method === "search")).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: "搜索工作台" }));
    expect(screen.getByRole("button", { name: "选择 status.wav" })).toBeVisible();
  });

  it("StrictMode cleanup prevents abandoned startup continuations and duplicate library reads", async () => {
    const current = harness();
    render(<StrictMode><App api={current.api} /></StrictMode>);
    await flush();
    expect(current.count("libraries")).toBe(1);
    expect(current.count("health")).toBe(1);
    expect(screen.getByRole("button", { name: "选择 status.wav" })).toBeVisible();
    await advance(3000);
    expect(current.count("jobs")).toBe(2);
  });
});

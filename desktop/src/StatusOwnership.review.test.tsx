import { act, cleanup, configure, fireEvent, getConfig, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import type { AudioFileRecord, Facets, Health, LibraryRecord, SearchResponse } from "./contracts";
import type { DesktopApi } from "./lib/backend";
import type { RequestScope, ScheduledRequest } from "./lib/request-scheduling";
import { emptyOrganization } from "./organization-model";
import { createStatusController, type IndexJob } from "./status-controller";

function deferred<Result>() {
  let resolve!: (value: Result) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<Result>((accept, fail) => { resolve = accept; reject = fail; });
  return { promise, resolve, reject };
}

const library: LibraryRecord = { id: "review", name: "Review", rootPath: "E:\\fixtures", status: "ready", fileCount: 7, failedCount: 0 };
const health: Health = { files: 7, vectors: 6, dataRoot: "E:\\fixtures", modelRoot: "E:\\fixtures", freeBytes: 1000 };
const facets: Facets = { categories: [], history: [] };
const file: AudioFileRecord = { id: 1, libraryId: "review", path: "E:\\fixtures\\review.wav", fileName: "review.wav", parentPath: "E:\\fixtures", extension: "wav", sizeBytes: 1, score: 1 };
const response = (name: string): SearchResponse => ({ results: [{ ...file, fileName: `${name}.wav` }], sessionId: name, total: 1, totalIsExact: true, hasMore: false, warning: null, elapsedMs: 1 });
type Stage = "libraries" | "jobs" | "health" | "facets";
const originalElementError = getConfig().getElementError;
const controllers: ReturnType<typeof createStatusController>[] = [];

async function flush() { await act(async () => {}); }
async function advance(milliseconds: number) { await act(async () => { await vi.advanceTimersByTimeAsync(milliseconds); }); }

function appHarness(scheduled = false) {
  const operations: { result: ReturnType<typeof deferred<unknown>>; cancel: ReturnType<typeof vi.fn>; params: Record<string, unknown>; scope: RequestScope }[] = [];
  const request = vi.fn((method: string): Promise<unknown> => {
    if (method === "list_workspaces") return Promise.resolve({ workspaces: [], activeId: null });
    if (method === "search_result_facets") return Promise.resolve(null);
    if (method === "health") return Promise.resolve(health);
    if (method === "jobs") return Promise.resolve([]);
    if (method === "facets") return Promise.resolve(facets);
    if (method === "organization") return Promise.resolve(emptyOrganization);
    if (method === "search") return Promise.resolve(response("initial"));
    if (method === "start_scan") return Promise.resolve({});
    return Promise.reject(new Error(`Unexpected review request: ${method}`));
  });
  const api: DesktopApi = {
    request: request as DesktopApi["request"],
    listLibraries: vi.fn().mockResolvedValue([library]),
    chooseLibrary: vi.fn().mockResolvedValue("E:\\fixtures"),
    scanLibrary: vi.fn(),
    searchAudio: vi.fn().mockResolvedValue([file]),
    inspectSoundSeekerIndex: vi.fn().mockResolvedValue({ detected: false, libraries: [] }),
    toAssetUrl: (path) => path,
  };
  if (scheduled) api.scheduledRequest = <Result,>(_method: string, params: Record<string, unknown>, scope: RequestScope) => {
    const result = deferred<unknown>();
    const cancel = vi.fn().mockResolvedValue({ scope, generation: operations.length + 1, status: "requested" });
    operations.push({ result, cancel, params, scope });
    return Object.assign(result.promise, { cancel }) as ScheduledRequest<Result>;
  };
  return { api, request, operations };
}

async function submit(query: string) {
  fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: query } });
  fireEvent.click(screen.getByRole("button", { name: /^搜索(?:中)?$/ }));
  await flush();
}

beforeEach(() => {
  vi.useFakeTimers();
  localStorage.clear();
  configure({ getElementError: (message) => new Error(message ?? "Review element assertion failed") });
});

afterEach(() => {
  cleanup();
  for (const controller of controllers.splice(0)) controller.dispose();
  vi.useRealTimers();
  vi.restoreAllMocks();
  configure({ getElementError: originalElementError });
  localStorage.clear();
});

describe("independent status ownership adversarial review", () => {
  const cases = [
    ...(["libraries", "jobs", "health"] as const).map((stage) => ({ phase: "poll" as const, stage })),
    ...(["libraries", "jobs", "health", "facets"] as const).map((stage) => ({ phase: "manual" as const, stage })),
  ].flatMap((entry) => (["resolve", "reject"] as const).map((outcome) => ({ ...entry, outcome })));

  it.each(cases)("serializes and coalesces after $phase $stage $outcome, leaving one live timer", async ({ phase, stage, outcome }) => {
    const publish = { libraries: vi.fn(), jobs: vi.fn(), health: vi.fn(), facets: vi.fn(), error: vi.fn() };
    const values: Record<Stage, unknown> = { libraries: [library], jobs: [], health, facets };
    const held = deferred<unknown>();
    const calls: Stage[] = [];
    let holdNext = false;
    let heldUsed = false;
    let inFlight = 0;
    let maximumInFlight = 0;
    const read = async (currentStage: Stage) => {
      calls.push(currentStage);
      inFlight++;
      maximumInFlight = Math.max(maximumInFlight, inFlight);
      try {
        if (holdNext && currentStage === stage) {
          holdNext = false;
          heldUsed = true;
          return await held.promise;
        }
        return values[currentStage];
      } finally { inFlight--; }
    };
    const api = {
      listLibraries: () => read("libraries") as Promise<LibraryRecord[]>,
      request: <Result,>(method: string) => read(method as Stage) as Promise<Result>,
    } as DesktopApi;
    const controller = createStatusController(api, () => true, publish);
    controllers.push(controller);
    await flush();
    holdNext = true;
    if (phase === "poll" && stage === "libraries") values.jobs = [{ id: "written", state: "completed", total: 1, completed: 1, failed: 0, current_path: "", error: "" }];
    const older = phase === "manual" ? controller.refresh() : Promise.resolve();
    if (phase === "poll") await advance(3000);
    else await flush();
    expect(heldUsed).toBe(true);
    const publicationCount = publish[stage].mock.calls.length;
    const before = calls.length;
    const pending = Array.from({ length: 40 }, () => controller.refresh());
    expect(new Set(pending).size).toBe(1);
    await advance(12000);
    expect(calls.length).toBe(before);
    expect(vi.getTimerCount()).toBe(0);
    if (outcome === "resolve") held.resolve(values[stage]);
    else held.reject(new Error("obsolete review status"));
    await Promise.all([older, ...pending]);
    expect(publish[stage].mock.calls.length).toBe(publicationCount + 1);
    expect(publish.error).not.toHaveBeenCalled();
    expect(maximumInFlight).toBe(1);
    expect(vi.getTimerCount()).toBe(1);
    const facetCount = publish.facets.mock.calls.length;
    await advance(9000);
    expect(publish.facets.mock.calls.length).toBe(facetCount);
    expect(vi.getTimerCount()).toBe(1);
  });

  it("does not wait for a blocked jobs request before starting native initial browse", async () => {
    const current = appHarness(true);
    const held = deferred<IndexJob[]>();
    const original = current.request.getMockImplementation()!;
    current.request.mockImplementation((method) => method === "jobs" ? held.promise : original(method));
    render(<App api={current.api} />);
    await flush();
    expect(current.operations.map(({ params }) => params)).toEqual([{ query: "" }]);
    await act(async () => current.operations[0].result.resolve(response("initial")));
    expect(screen.queryByRole("button", { name: "选择 initial.wav" }) !== null).toBe(true);
    expect(current.request.mock.calls.filter(([method]) => method === "health")).toHaveLength(0);
    await act(async () => held.resolve([]));
  });

  it.each(["resolve", "reject"] as const)("late initial browse %s cannot clear a newer cancellation handle", async (outcome) => {
    const current = appHarness(true);
    render(<App api={current.api} />);
    await flush();
    await submit("second");
    expect(current.operations[0].cancel).toHaveBeenCalledTimes(1);
    await act(async () => {
      if (outcome === "resolve") current.operations[0].result.resolve(response("obsolete"));
      else current.operations[0].result.reject(new Error("obsolete initial browse"));
    });
    await submit("third");
    expect(current.operations[1].cancel).toHaveBeenCalledTimes(1);
    expect(current.operations[2].cancel).not.toHaveBeenCalled();
    await act(async () => current.operations[2].result.resolve(response("third")));
    await act(async () => current.operations[1].result.resolve(response("second")));
    expect(screen.queryByRole("button", { name: "选择 third.wav" }) !== null).toBe(true);
    expect(screen.queryByRole("button", { name: "选择 second.wav" }) === null).toBe(true);
    expect(screen.queryByRole("alert") === null).toBe(true);
  });

  it.each(["resolve", "reject"] as const)("A-B-A API reuse never revives first A's startup health or browse %s", async (outcome) => {
    const previous = appHarness(true);
    const intermediate = appHarness();
    const oldHealth = deferred<Health>();
    const original = previous.request.getMockImplementation()!;
    let firstHealth = true;
    previous.request.mockImplementation((method) => {
      if (method === "health" && firstHealth) { firstHealth = false; return oldHealth.promise; }
      return original(method);
    });
    const view = render(<App api={previous.api} />);
    await flush();
    view.rerender(<App api={intermediate.api} />);
    await flush();
    view.rerender(<App api={previous.api} />);
    await flush();
    expect(previous.operations).toHaveLength(2);
    await act(async () => previous.operations[1].result.resolve(response("current-A")));
    const callsBefore = previous.request.mock.calls.length;
    await act(async () => {
      if (outcome === "resolve") {
        oldHealth.resolve({ ...health, files: 999 });
        previous.operations[0].result.resolve(response("obsolete-A"));
      } else {
        oldHealth.reject(new Error("obsolete A health"));
        previous.operations[0].result.reject(new Error("obsolete A browse"));
      }
    });
    expect(previous.request.mock.calls.length).toBe(callsBefore);
    expect(screen.queryByText("AI 向量 6 / 999") === null).toBe(true);
    expect(screen.queryByRole("button", { name: "选择 current-A.wav" }) !== null).toBe(true);
    expect(screen.queryByRole("alert") === null).toBe(true);
    await advance(3000);
    expect(previous.request.mock.calls.slice(callsBefore).map(([method]) => method)).toEqual(["search_result_facets", "jobs", "health"]);
  });

  it.each(["manual supersession", "transient rejection"] as const)("preserves initial browse after startup libraries have a %s", async (cause) => {
    const current = appHarness();
    const libraries = deferred<LibraryRecord[]>();
    vi.mocked(current.api.listLibraries).mockReturnValueOnce(libraries.promise);
    render(<App api={current.api} />);
    await flush();
    if (cause === "manual supersession") {
      fireEvent.click(screen.getByRole("button", { name: "添加素材库" }));
      await flush();
      await act(async () => libraries.resolve([library]));
    } else {
      await act(async () => libraries.reject(new Error("temporary library read failure")));
      await advance(3000);
    }
    expect(current.api.listLibraries).toHaveBeenCalledTimes(2);
    expect(screen.queryByText("7 个素材已建立元数据索引") !== null).toBe(true);
    await advance(9000);
    const initialSearches = current.request.mock.calls.filter(([method]) => method === "search").length;
    await submit("recovery control");
    expect(screen.queryByRole("button", { name: "选择 initial.wav" }) !== null).toBe(true);
    expect(initialSearches).toBe(1);
  });

  it("status recovery must not start a delayed browse after the user takes search ownership", async () => {
    const current = appHarness(true);
    const libraries = deferred<LibraryRecord[]>();
    vi.mocked(current.api.listLibraries).mockReturnValueOnce(libraries.promise);
    render(<App api={current.api} />);
    await flush();
    await act(async () => libraries.reject(new Error("temporary library read failure")));
    await submit("foreground");
    await advance(3000);
    expect(current.operations).toHaveLength(1);
    expect(current.operations[0].params.query).toBe("foreground");
    await act(async () => current.operations[0].result.resolve(response("foreground")));
    await advance(9000);
    expect(current.operations).toHaveLength(1);
    expect(current.operations[0].cancel).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "选择 foreground.wav" }) !== null).toBe(true);
  });
});

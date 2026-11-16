import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import App from "./App";
import type { DesktopApi } from "./lib/backend";
import type { SearchResponse } from "./contracts";
import { thumbnailQueue, type ThumbnailResult } from "./thumbnail-queue";

const file = (id: number) => ({ id, libraryId: "fixture", fileName: `${id}.wav`, path: `E:\\fixture\\${id}.wav`, parentPath: "E:\\fixture", extension: "wav", sizeBytes: 40, score: null });
const response: SearchResponse = { sessionId: "real-session", results: [file(3)], total: 401, totalIsExact: true, hasMore: true, elapsedMs: 1, warning: null };
const waveform = (id: number): ThumbnailResult => ({ fileId: id, sourceIdentity: "a".repeat(64), peaks: [.1, .9], duration: 2, channels: 2, sampleRate: 48000 });
function deferred<Value>() {
  let resolve!: (value: Value) => void;
  let reject!: (error: Error) => void;
  const promise = new Promise<Value>((accept, fail) => { resolve = accept; reject = fail; });
  return { promise, resolve, reject };
}
function backend() {
  const searches: ReturnType<typeof deferred<SearchResponse>>[] = [];
  const thumbnails: ReturnType<typeof deferred<ThumbnailResult>>[] = [];
  const cancel = vi.fn().mockResolvedValue({ status: "requested" });
  const request = vi.fn(async (method: string) => {
    if (method === "list_workspaces") return { activeId: null, workspaces: [] };
    if (method === "list_search_nodes") return { version: 1, nodes: [], activeId: null, limits: { maxNodes: 32, maxRows: 2000000, maxBytes: 134217728 } };
    if (method === "jobs") return [];
    if (method === "health") return { files: 401, vectors: 0, freeBytes: 0 };
    return new Promise(() => {});
  });
  const scheduledRequest = vi.fn((method: string) => {
    if (method === "search") {
      const pending = deferred<SearchResponse>(); searches.push(pending);
      return Object.assign(pending.promise, { cancel });
    }
    const pending = deferred<ThumbnailResult>(); thumbnails.push(pending);
    return Object.assign(pending.promise, { cancel });
  });
  const api = { request, scheduledRequest, listLibraries: async () => [], toAssetUrl: (path: string) => path } as unknown as DesktopApi;
  return { api, request, scheduledRequest, searches, thumbnails, cancel };
}
const submit = (query: string) => {
  const input = screen.getByRole("searchbox", { name: "搜索音效" });
  fireEvent.change(input, { target: { value: query } });
  fireEvent.submit(input.closest("form")!);
};
const tick = () => act(async () => { await new Promise((resolve) => setTimeout(resolve, 120)); });
beforeEach(() => localStorage.clear());

it("holds queued thumbnails until foreground search settles, without awaiting facets, autosave or history", async () => {
  const test = backend();
  render(<App api={test.api} />);
  submit("door");
  await waitFor(() => expect(test.searches).toHaveLength(1));
  const leave = thumbnailQueue(test.api).subscribe(file(1), vi.fn());
  await tick();
  expect(test.thumbnails).toHaveLength(0);
  await act(async () => { test.searches[0].resolve(response); });
  expect(screen.getByRole("button", { name: "选择 3.wav" })).toBeVisible();
  expect(screen.getByLabelText("结果内容 搜索结果")).toHaveAttribute("aria-busy", "false");
  expect(screen.getByRole("button", { name: "下一页" })).toBeEnabled();
  expect(screen.getByLabelText("结果分类标签")).toHaveTextContent("401 条");
  expect(test.request.mock.calls.some(([method]) => method === "save_search_node")).toBe(true);
  expect(test.request.mock.calls.some(([method]) => method === "organization")).toBe(true);
  await tick();
  expect(test.thumbnails).toHaveLength(1);
  expect(test.request.mock.calls.some(([method]) => method === "facets")).toBe(true);
  expect(test.request.mock.calls.some(([method]) => method === "search_result_facets")).toBe(true);
  leave();
});

it("preempts only the active thumbnail and ignores its late reply until all overlapping searches settle", async () => {
  const test = backend();
  render(<App api={test.api} />);
  const listener = vi.fn();
  const leave = thumbnailQueue(test.api).subscribe(file(1), listener);
  await tick();
  expect(test.thumbnails).toHaveLength(1);
  submit("first");
  await waitFor(() => expect(test.searches).toHaveLength(1));
  expect(test.cancel).toHaveBeenCalledTimes(1);
  submit("second");
  await waitFor(() => expect(test.searches).toHaveLength(2));
  expect(test.cancel).toHaveBeenCalledTimes(2);
  await act(async () => { test.thumbnails[0].resolve(waveform(1)); test.searches[1].resolve(response); });
  await tick();
  expect(test.thumbnails).toHaveLength(1);
  expect(listener).not.toHaveBeenCalledWith(expect.objectContaining({ status: "ready" }));
  await act(async () => { test.searches[0].reject(new Error("cancelled")); });
  await tick();
  expect(test.thumbnails).toHaveLength(2);
  await act(async () => { test.thumbnails[1].resolve(waveform(1)); });
  expect(listener).toHaveBeenLastCalledWith({ status: "ready", value: waveform(1) });
  expect(screen.getByRole("button", { name: "选择 3.wav" })).toBeVisible();
  leave();
});

it("isolates API lifetimes and releases thumbnails on search failure", async () => {
  const test = backend();
  const other = backend();
  const view = render(<App api={test.api} />);
  submit("old");
  await waitFor(() => expect(test.searches).toHaveLength(1));
  const leave = thumbnailQueue(test.api).subscribe(file(1), vi.fn());
  view.rerender(<App api={other.api} />);
  const leaveOther = thumbnailQueue(other.api).subscribe(file(2), vi.fn());
  await tick();
  expect(other.thumbnails).toHaveLength(1);
  expect(test.thumbnails).toHaveLength(0);
  await act(async () => { test.searches[0].reject(new Error("old failure")); });
  await tick();
  expect(test.thumbnails).toHaveLength(1);
  expect(screen.queryByText("old failure")).not.toBeInTheDocument();
  leave(); leaveOther();
});

it("does not strand the queue if foreground submission throws synchronously", async () => {
  const test = backend();
  test.scheduledRequest.mockImplementationOnce(() => { throw new Error("submission failed"); });
  render(<App api={test.api} />);
  submit("door");
  await screen.findByText("submission failed");
  const leave = thumbnailQueue(test.api).subscribe(file(1), vi.fn());
  await tick();
  expect(test.thumbnails).toHaveLength(1);
  leave();
});

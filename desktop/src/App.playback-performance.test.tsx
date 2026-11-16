import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import App from "./App";
import type { DesktopApi } from "./lib/backend";
import { emptyOrganization } from "./organization-model";

vi.mock("./WaveformPlayer", () => ({ default: ({ onPlayed }: { onPlayed: () => void }) => <button onClick={onPlayed}>性能测试试听</button> }));
vi.mock("./Organizer", () => ({ default: ({ visible }: { visible: boolean }) => visible ? <div>性能测试素材管理</div> : null }));

function harness(record?: () => Promise<unknown>) {
  const source = { id: 1, libraryId: "library", path: "E:\\sound.wav", fileName: "sound.wav", extension: "wav", parentPath: "E:\\", sizeBytes: 5, score: .5 };
  const request = vi.fn(async (method: string) => {
    if (method === "list_workspaces") return { workspaces: [], activeId: null };
    if (method === "search_result_facets") return null;
    if (method === "organization") return emptyOrganization;
    if (method === "record_interaction") return record ? record() : { recorded: 1 };
    if (method === "jobs") return [];
    if (method === "list_search_nodes") return null;
    if (method === "health") return { files: 1, vectors: 1, freeBytes: 1000 };
    if (method === "facets") return { categories: [], history: [] };
    if (method === "search") return { sessionId: "parent", results: [source], total: 1, hasMore: false, elapsedMs: 1, totalIsExact: true };
    if (method === "preview") return { path: "E:\\preview.wav", duration: 1, peaks: [.5], fileId: 1, sourceIdentity: "identity" };
    return null;
  });
  const api = { request, toAssetUrl: (path: string) => path, listLibraries: async () => [{ id: "library", name: "Fixture", rootPath: "E:\\", fileCount: 1, failedCount: 0, status: "ready" }], inspectSoundSeekerIndex: async () => ({ detected: false, libraries: [] }) } as unknown as DesktopApi;
  return { api, request, count: (method: string) => request.mock.calls.filter(([called]) => called === method).length };
}

async function selectSource() {
  fireEvent.click(await screen.findByRole("button", { name: "选择 sound.wav" }));
  return screen.findByRole("button", { name: "性能测试试听" });
}

beforeEach(() => localStorage.clear());

it("records each audition without reloading the hidden organizer, then refreshes when opened", async () => {
  const backend = harness();
  render(<App api={backend.api} />);
  const audition = await selectSource();
  const initialReads = backend.count("organization");
  for (let repeat = 0; repeat < 5; repeat++) await act(async () => fireEvent.click(audition));
  expect(backend.count("record_interaction")).toBe(5);
  expect(backend.count("organization")).toBe(initialReads);
  fireEvent.click(screen.getByRole("button", { name: "素材管理" }));
  await waitFor(() => expect(backend.count("organization")).toBe(initialReads + 1));
  await act(async () => fireEvent.click(audition));
  expect(backend.count("organization")).toBe(initialReads + 2);
});

it("does not refresh an organizer closed before the interaction write finishes", async () => {
  let finish!: () => void;
  const pending = new Promise<void>((resolve) => { finish = resolve; });
  const backend = harness(() => pending);
  render(<App api={backend.api} />);
  const audition = await selectSource();
  fireEvent.click(screen.getByRole("button", { name: "素材管理" }));
  await screen.findByText("性能测试素材管理");
  await act(async () => fireEvent.click(audition));
  const initialReads = backend.count("organization");
  fireEvent.click(screen.getByRole("button", { name: "库与索引" }));
  await act(async () => finish());
  expect(backend.count("organization")).toBe(initialReads);
});

it("drops stale interaction errors after the API lifetime changes", async () => {
  let fail!: (reason: Error) => void;
  const pending = new Promise<void>((_resolve, reject) => { fail = reject; });
  const first = harness(() => pending);
  const app = render(<App api={first.api} />);
  const audition = await selectSource();
  await act(async () => fireEvent.click(audition));
  app.rerender(<App api={harness().api} />);
  await act(async () => fail(new Error("old playback write failed")));
  expect(screen.queryByText("Error: old playback write failed")).toBeNull();
});

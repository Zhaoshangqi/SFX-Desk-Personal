import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import Organizer from "./Organizer";
import type { DesktopApi } from "./lib/backend";
import { emptyOrganization, type Collection, type PlaylistPage } from "./organization-model";
import { NativeTransfers } from "./lib/native-transfer";

const first: Collection = { id: "first", name: "第一列表", kind: "playlist", parent_id: null, description: "", position: 0, revision: 3 };
const second: Collection = { ...first, id: "second", name: "第二列表", position: 1, revision: 8 };

it("releases native ownership before history and never cancels another component's later drag", async () => {
  let finishHistory!: () => void;
  let finishLater!: (value: unknown) => void;
  let nativeCount = 0;
  const invoke = vi.fn((method: string) => {
    if (method === "create_transfer_intent") return Promise.resolve({ id: crypto.randomUUID() });
    if (method === "transfer_files") return ++nativeCount === 1 ? Promise.resolve({ status: "dropped", effect: 1 }) : new Promise((resolve) => { finishLater = resolve; });
    return Promise.resolve();
  });
  const transfers = new NativeTransfers(invoke, window);
  const file = { id: 1, libraryId: "lib", path: "E:\\audio.wav", fileName: "audio.wav", parentPath: "E:\\", extension: "wav", sizeBytes: 100, score: 0 };
  const request = vi.fn((method: string) => method === "record_interaction" ? new Promise<void>((resolve) => { finishHistory = resolve; }) : Promise.resolve({ collection: first, items: [file], total: 1, hasMore: false }));
  const api = { request, transferFiles: (fileIds: number[], clipboard: boolean) => transfers.transfer("transfer_files", { fileIds, clipboard }) } as unknown as DesktopApi;
  const props = { api, visible: true, data: { ...emptyOrganization, collections: [first] }, libraries: [], selected: null, refreshVersion: 0, onChanged: vi.fn().mockResolvedValue(undefined), onSelect: vi.fn(), onSearch: vi.fn(), onStudio: vi.fn() };
  const user = userEvent.setup();
  const view = render(<Organizer {...props} />);
  await user.click(screen.getByRole("button", { name: "打开 第一列表" }));
  fireEvent.dragStart(await screen.findByRole("button", { name: "选择 audio.wav" }));
  await waitFor(() => expect(request).toHaveBeenCalledWith("record_interaction", { file_ids: [1], action: "drag" }));
  const later = transfers.transfer("transfer_files", { fileIds: [2], clipboard: false });
  await Promise.resolve();
  view.rerender(<Organizer {...props} visible={false} />);
  expect(invoke.mock.calls.some(([method]) => method === "cancel_transfer_intent")).toBe(false);
  await act(async () => { finishLater({ status: "not_started", effect: 0 }); await later; finishHistory(); });
});

it("allows another playlist transfer while prior usage persistence is still pending", async () => {
  const file = { id: 1, libraryId: "lib", path: "E:\\audio.wav", fileName: "audio.wav", parentPath: "E:\\", extension: "wav", sizeBytes: 100, score: 0 };
  let finishHistory!: () => void;
  const history = new Promise<void>((resolve) => { finishHistory = resolve; });
  const request = vi.fn((method: string) => method === "record_interaction" ? history : Promise.resolve({ collection: first, items: [file], total: 1, hasMore: false }));
  const transferFiles = vi.fn().mockResolvedValue({ status: "dropped", effect: 1 });
  const user = userEvent.setup();
  render(<Organizer api={{ request, transferFiles } as unknown as DesktopApi} visible data={{ ...emptyOrganization, collections: [first] }} libraries={[]} selected={null} refreshVersion={0} onChanged={vi.fn().mockResolvedValue(undefined)} onSelect={vi.fn()} onSearch={vi.fn()} onStudio={vi.fn()} />);
  await user.click(screen.getByRole("button", { name: "打开 第一列表" }));
  const row = await screen.findByRole("button", { name: "选择 audio.wav" });
  fireEvent.dragStart(row);
  await act(async () => {});
  fireEvent.dragStart(row);
  expect(transferFiles).toHaveBeenCalledTimes(2);
  await act(async () => { finishHistory(); });
});

it("locks collection editing while a save is pending", async () => {
  let finishSave!: (value: Collection) => void;
  const request = vi.fn((method: string) => method === "save_collection" ? new Promise<Collection>((resolve) => { finishSave = resolve; }) : Promise.resolve({ collection: first, items: [], total: 0, hasMore: false }));
  const user = userEvent.setup();
  render(<Organizer api={{ request } as unknown as DesktopApi} visible data={{ ...emptyOrganization, collections: [first, second] }} libraries={[]} selected={null} refreshVersion={0} onChanged={vi.fn().mockResolvedValue(undefined)} onSelect={vi.fn()} onSearch={vi.fn()} onStudio={vi.fn()} />);
  await user.click(screen.getByRole("button", { name: "打开 第一列表" }));
  await user.click(screen.getByRole("button", { name: "保存修改" }));
  expect(screen.getByLabelText("集合名称")).toBeDisabled();
  expect(screen.getByLabelText("集合描述")).toBeDisabled();
  expect(screen.getByLabelText("上级文件夹")).toBeDisabled();
  expect(screen.getByRole("button", { name: "新建播放列表" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "打开 第二列表" })).toBeDisabled();
  await act(async () => finishSave(first));
  await waitFor(() => expect(screen.getByLabelText("集合名称")).toBeEnabled());
});

it("does not expose stale playlist rows while a different page loads", async () => {
  let finishPage!: (value: PlaylistPage) => void;
  const file = { id: 1, libraryId: "lib", path: "E:\\audio.wav", fileName: "audio.wav", parentPath: "E:\\", extension: "wav", sizeBytes: 100, score: 0 };
  const request = vi.fn((method: string, params?: Record<string, unknown>) => {
    if (method === "playlist_items" && params?.offset === 200) return new Promise<PlaylistPage>((resolve) => { finishPage = resolve; });
    return Promise.resolve({ collection: first, items: [file], total: 201, hasMore: true });
  });
  const user = userEvent.setup();
  render(<Organizer api={{ request } as unknown as DesktopApi} visible data={{ ...emptyOrganization, collections: [first] }} libraries={[]} selected={file} refreshVersion={0} onChanged={vi.fn().mockResolvedValue(undefined)} onSelect={vi.fn()} onSearch={vi.fn()} onStudio={vi.fn()} />);
  await user.click(screen.getByRole("button", { name: "打开 第一列表" }));
  await screen.findByRole("button", { name: "选择 audio.wav" });
  await user.click(screen.getByRole("button", { name: "下一页" }));
  expect(screen.queryByRole("button", { name: "选择 audio.wav" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "从列表移除" })).toBeDisabled();
  await act(async () => finishPage({ collection: first, items: [], total: 201, hasMore: false }));
});

it("retains the revision from when editing began after a restore refresh", async () => {
  const request = vi.fn(async (method: string) => {
    if (method === "save_collection") throw new Error("列表已被更新，请刷新后重试");
    return { collection: first, items: [], total: 0, hasMore: false };
  });
  const props = { api: { request } as unknown as DesktopApi, visible: true, libraries: [], selected: null, refreshVersion: 0, onChanged: vi.fn().mockResolvedValue(undefined), onSelect: vi.fn(), onSearch: vi.fn(), onStudio: vi.fn() };
  const user = userEvent.setup();
  const view = render(<Organizer {...props} data={{ ...emptyOrganization, collections: [first] }} />);
  await user.click(screen.getByRole("button", { name: "打开 第一列表" }));
  await user.type(screen.getByLabelText("集合名称"), "待保存编辑");
  view.rerender(<Organizer {...props} refreshVersion={1} data={{ ...emptyOrganization, collections: [{ ...first, name: "恢复后的名称", revision: 9 }] }} />);
  await user.click(screen.getByRole("button", { name: "保存修改" }));
  await waitFor(() => expect(request).toHaveBeenCalledWith("save_collection", expect.objectContaining({ expected_revision: 3, name: "第一列表待保存编辑" })));
});

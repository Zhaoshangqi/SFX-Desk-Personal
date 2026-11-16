import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import MetadataEditor from "./MetadataEditor";
import type { DesktopApi } from "./lib/backend";

function deferred<Value>() {
  let resolve!: (value: Value) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<Value>((accept, decline) => { resolve = accept; reject = decline; });
  return { promise, resolve, reject };
}

const detail = (fileId: number) => ({ tags: [`tag-${fileId}`], favoriteNote: `note-${fileId}` });
function backend(intercept?: (method: string, params: Record<string, unknown>) => unknown) {
  const request = vi.fn(async (method: string, params: Record<string, unknown>) => {
    const override = intercept?.(method, params);
    if (override !== undefined) return override;
    return method === "detail" ? detail(Number(params.file_id)) : {};
  });
  return { api: { request } as unknown as DesktopApi, request };
}
const save = () => screen.getByRole("button", { name: "收藏并保存备注" });
const note = () => screen.getByRole("textbox", { name: "收藏备注" });
const tags = () => screen.getByRole("textbox", { name: "批量标签" });
const loaded = (fileId = 1) => waitFor(() => expect(note()).toHaveValue(`note-${fileId}`));

describe("MetadataEditor owner lifetimes", () => {
  it("blocks writes until the initial detail succeeds", async () => {
    const pending = deferred<unknown>();
    const service = backend((method) => method === "detail" ? pending.promise : undefined);
    render(<MetadataEditor api={service.api} fileId={1} fileIds={[1]} refreshVersion={0} onChanged={vi.fn()} />);
    expect(save()).toBeDisabled();
    fireEvent.click(save());
    expect(service.request.mock.calls.filter(([method]) => method === "batch_annotate")).toHaveLength(0);
    await act(async () => { pending.resolve(detail(1)); });
    expect(save()).toBeEnabled();
  });

  it.each(["file", "api"])("blanks target-specific state immediately on %s owner change", async (change) => {
    const pending = deferred<unknown>();
    const original = backend((method, params) => method === "detail" && params.file_id === 2 ? pending.promise : undefined);
    const replacement = backend((method) => method === "detail" ? pending.promise : undefined);
    const props = { api: original.api, fileId: 1, fileIds: [1], refreshVersion: 0, onChanged: vi.fn() };
    const editor = render(<MetadataEditor {...props} />);
    await loaded();
    fireEvent.change(note(), { target: { value: "private dirty note" } });
    fireEvent.change(tags(), { target: { value: "private tag draft" } });
    editor.rerender(<MetadataEditor {...props} api={change === "api" ? replacement.api : original.api} fileId={change === "file" ? 2 : 1} fileIds={change === "file" ? [2] : [1]} />);
    expect(note()).toHaveValue("");
    expect(tags()).toHaveValue("");
    expect(screen.queryByText("tag-1")).toBeNull();
    expect(save()).toBeDisabled();
    await act(async () => { pending.resolve(detail(2)); });
    expect(note()).toHaveValue("note-2");
  });

  it("keeps same-file dirty drafts through a metadata refresh", async () => {
    const pending = deferred<unknown>();
    let reads = 0;
    const service = backend((method) => method === "detail" && ++reads > 1 ? pending.promise : undefined);
    const props = { api: service.api, fileId: 1, fileIds: [1], refreshVersion: 0, onChanged: vi.fn() };
    const editor = render(<MetadataEditor {...props} />);
    await loaded();
    fireEvent.change(note(), { target: { value: "mine" } });
    fireEvent.change(tags(), { target: { value: "draft-tags" } });
    editor.rerender(<MetadataEditor {...props} refreshVersion={1} />);
    await act(async () => { pending.resolve({ tags: ["fresh-tag"], favoriteNote: "server-note" }); });
    expect(note()).toHaveValue("mine");
    expect(tags()).toHaveValue("draft-tags");
    expect(screen.getByText("fresh-tag")).toBeInTheDocument();
    expect(save()).toBeEnabled();
  });

  it("refreshes an untouched same-file note", async () => {
    let reads = 0;
    const service = backend((method) => method === "detail" && ++reads > 1 ? { tags: [], favoriteNote: "new server note" } : undefined);
    const props = { api: service.api, fileId: 1, fileIds: [1], refreshVersion: 0, onChanged: vi.fn() };
    const editor = render(<MetadataEditor {...props} />);
    await loaded();
    editor.rerender(<MetadataEditor {...props} refreshVersion={1} />);
    await waitFor(() => expect(note()).toHaveValue("new server note"));
  });

  it("stays write-disabled after initial detail failure and recovers on refresh", async () => {
    let fail = true;
    const service = backend((method) => method === "detail" && fail ? Promise.reject(new Error("detail failed")) : undefined);
    const props = { api: service.api, fileId: 1, fileIds: [1], refreshVersion: 0, onChanged: vi.fn() };
    const editor = render(<MetadataEditor {...props} />);
    await screen.findByText("Error: detail failed");
    expect(save()).toBeDisabled();
    fail = false;
    editor.rerender(<MetadataEditor {...props} refreshVersion={1} />);
    await loaded();
    expect(save()).toBeEnabled();
  });

  it("retries a failed initial read without changing selection or writing records", async () => {
    const retry = deferred<unknown>();
    let reads = 0;
    const service = backend((method) => method === "detail" ? ++reads === 1 ? Promise.reject(new Error("initial read failed")) : retry.promise : undefined);
    const changed = vi.fn().mockResolvedValue(undefined);
    render(<MetadataEditor api={service.api} fileId={1} fileIds={[1]} refreshVersion={0} onChanged={changed} />);
    fireEvent.click(await screen.findByRole("button", { name: "重试读取素材记录" }));
    expect(save()).toBeDisabled();
    expect(service.request.mock.calls).toEqual([["detail", { file_id: 1 }], ["detail", { file_id: 1 }]]);
    await act(async () => { retry.resolve(detail(1)); });
    expect(note()).toHaveValue("note-1");
    expect(save()).toBeEnabled();
    expect(screen.queryByRole("button", { name: "重试读取素材记录" })).toBeNull();
    expect(screen.queryByText("Error: initial read failed")).toBeNull();
    expect(changed).not.toHaveBeenCalled();
  });

  it("preserves same-file dirty drafts when retrying a failed refresh", async () => {
    const retry = deferred<unknown>();
    let reads = 0;
    const service = backend((method) => {
      if (method !== "detail") return undefined;
      reads++;
      if (reads === 2) return Promise.reject(new Error("refresh failed"));
      if (reads === 3) return retry.promise;
      return undefined;
    });
    const props = { api: service.api, fileId: 1, fileIds: [1], refreshVersion: 0, onChanged: vi.fn() };
    const editor = render(<MetadataEditor {...props} />);
    await loaded();
    fireEvent.change(note(), { target: { value: "mine" } });
    fireEvent.change(tags(), { target: { value: "draft-tags" } });
    editor.rerender(<MetadataEditor {...props} refreshVersion={1} />);
    fireEvent.click(await screen.findByRole("button", { name: "重试读取素材记录" }));
    await act(async () => { retry.resolve({ tags: ["retried-tag"], favoriteNote: "server-note" }); });
    expect(note()).toHaveValue("mine");
    expect(tags()).toHaveValue("draft-tags");
    expect(screen.getByText("retried-tag")).toBeInTheDocument();
    expect(service.request.mock.calls.every(([method]) => method === "detail")).toBe(true);
  });

  it("does not offer read retry for a write error or erase that error on a read refresh", async () => {
    const service = backend((method) => method === "batch_annotate" ? Promise.reject(new Error("write failed")) : undefined);
    const props = { api: service.api, fileId: 1, fileIds: [1], refreshVersion: 0, onChanged: vi.fn() };
    const editor = render(<MetadataEditor {...props} />);
    await loaded();
    fireEvent.click(save());
    await screen.findByText("Error: write failed");
    expect(screen.queryByRole("button", { name: "重试读取素材记录" })).toBeNull();
    editor.rerender(<MetadataEditor {...props} refreshVersion={1} />);
    await act(async () => {});
    expect(screen.getByText("Error: write failed")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "重试读取素材记录" })).toBeNull();
  });

  it.each(["file", "api"])("rejects a late read retry failure after %s owner changes", async (change) => {
    const retry = deferred<unknown>();
    let reads = 0;
    const original = backend((method, params) => method === "detail" && params.file_id === 1 ? ++reads === 1 ? Promise.reject(new Error("initial read failed")) : retry.promise : undefined);
    const replacement = backend();
    const props = { api: original.api, fileId: 1, fileIds: [1], refreshVersion: 0, onChanged: vi.fn() };
    const editor = render(<MetadataEditor {...props} />);
    fireEvent.click(await screen.findByRole("button", { name: "重试读取素材记录" }));
    editor.rerender(<MetadataEditor {...props} api={change === "api" ? replacement.api : original.api} fileId={change === "file" ? 2 : 1} fileIds={change === "file" ? [2] : [1]} />);
    await loaded(change === "file" ? 2 : 1);
    await act(async () => { retry.reject(new Error("obsolete retry failed")); });
    expect(screen.queryByText(/obsolete retry failed/)).toBeNull();
    expect(screen.queryByRole("button", { name: "重试读取素材记录" })).toBeNull();
    expect(save()).toBeEnabled();
  });

  it.each(["file", "api", "unmount"])("does not notify an obsolete owner after a pending write and %s", async (change) => {
    const pending = deferred<unknown>();
    const original = backend((method) => method === "batch_annotate" ? pending.promise : undefined);
    const replacement = backend();
    const changed = vi.fn().mockResolvedValue(undefined);
    const props = { api: original.api, fileId: 1, fileIds: [1], refreshVersion: 0, onChanged: changed };
    const editor = render(<MetadataEditor {...props} />);
    await loaded();
    fireEvent.click(save());
    if (change === "unmount") editor.unmount();
    else editor.rerender(<MetadataEditor {...props} api={change === "api" ? replacement.api : original.api} fileId={change === "file" ? 2 : 1} fileIds={change === "file" ? [2] : [1]} />);
    await act(async () => { pending.resolve({}); });
    expect(changed).not.toHaveBeenCalled();
    if (change !== "unmount") expect(screen.queryByText(/已更新 .*素材的个人记录/)).toBeNull();
  });

  it("freezes the submitted file IDs", async () => {
    const pending = deferred<unknown>();
    const service = backend((method) => method === "batch_annotate" ? pending.promise : undefined);
    const fileIds = [1, 2];
    render(<MetadataEditor api={service.api} fileId={1} fileIds={fileIds} refreshVersion={0} onChanged={vi.fn()} />);
    await loaded();
    fireEvent.click(save());
    fileIds.push(99);
    expect(service.request).toHaveBeenCalledWith("batch_annotate", { file_ids: [1, 2], favorite: true, note: "note-1" });
    await act(async () => { pending.resolve({}); });
    expect(await screen.findByText("已更新 2 个素材的个人记录")).toBeInTheDocument();
  });

  it.each(["resolve", "reject"] as const)("does not apply old callback %s or finally onto a new owner's pending write", async (settle) => {
    const firstWrite = deferred<unknown>();
    const secondWrite = deferred<unknown>();
    const callback = deferred<void>();
    const service = backend((method, params) => method === "batch_annotate" ? (params.file_ids as number[])[0] === 1 ? firstWrite.promise : secondWrite.promise : undefined);
    const originalChanged = vi.fn(() => callback.promise);
    const nextChanged = vi.fn().mockResolvedValue(undefined);
    const editor = render(<MetadataEditor api={service.api} fileId={1} fileIds={[1]} refreshVersion={0} onChanged={originalChanged} />);
    await loaded();
    fireEvent.click(save());
    await act(async () => { firstWrite.resolve({}); });
    expect(originalChanged).toHaveBeenCalledOnce();
    editor.rerender(<MetadataEditor api={service.api} fileId={2} fileIds={[2]} refreshVersion={0} onChanged={nextChanged} />);
    await loaded(2);
    expect(save()).toBeEnabled();
    fireEvent.change(tags(), { target: { value: "second-owner-draft" } });
    fireEvent.click(save());
    await act(async () => { if (settle === "resolve") callback.resolve(); else callback.reject(new Error("obsolete callback error")); });
    expect(save()).toBeDisabled();
    expect(tags()).toHaveValue("second-owner-draft");
    expect(screen.queryByText(/obsolete callback error|已更新 .*素材的个人记录/)).toBeNull();
    await act(async () => { secondWrite.resolve({}); });
    expect(nextChanged).toHaveBeenCalledOnce();
    expect(save()).toBeEnabled();
  });

  it("ignores stale read and write completions after returning to the same file ID", async () => {
    const pendingWrite = deferred<unknown>();
    const pendingRead = deferred<unknown>();
    let firstReads = 0;
    const service = backend((method, params) => {
      if (method === "batch_annotate") return pendingWrite.promise;
      if (method === "detail" && params.file_id === 1 && ++firstReads === 2) return pendingRead.promise;
      return undefined;
    });
    const changed = vi.fn().mockResolvedValue(undefined);
    const props = { api: service.api, fileId: 1, fileIds: [1], refreshVersion: 0, onChanged: changed };
    const editor = render(<MetadataEditor {...props} />);
    await loaded();
    fireEvent.click(save());
    editor.rerender(<MetadataEditor {...props} refreshVersion={1} />);
    editor.rerender(<MetadataEditor {...props} fileId={2} fileIds={[2]} refreshVersion={1} />);
    await loaded(2);
    editor.rerender(<MetadataEditor {...props} refreshVersion={1} />);
    await loaded();
    fireEvent.change(note(), { target: { value: "new lifetime note" } });
    fireEvent.change(tags(), { target: { value: "new lifetime tags" } });
    await act(async () => { pendingWrite.resolve({}); pendingRead.resolve({ tags: ["old tags"], favoriteNote: "old note" }); });
    expect(changed).not.toHaveBeenCalled();
    expect(note()).toHaveValue("new lifetime note");
    expect(tags()).toHaveValue("new lifetime tags");
    editor.rerender(<MetadataEditor {...props} refreshVersion={2} />);
    await act(async () => {});
    expect(note()).toHaveValue("new lifetime note");
  });

  it("does not replace a just-saved note with a refresh started before the write acknowledgement", async () => {
    const refresh = deferred<unknown>();
    const write = deferred<unknown>();
    const callback = deferred<void>();
    let reads = 0;
    const service = backend((method) => {
      if (method === "batch_annotate") return write.promise;
      if (method === "detail" && ++reads > 1) return refresh.promise;
      return undefined;
    });
    const props = { api: service.api, fileId: 1, fileIds: [1], refreshVersion: 0, onChanged: () => callback.promise };
    const editor = render(<MetadataEditor {...props} />);
    await loaded();
    fireEvent.change(note(), { target: { value: "saved note" } });
    editor.rerender(<MetadataEditor {...props} refreshVersion={1} />);
    fireEvent.click(save());
    await act(async () => { write.resolve({}); });
    await act(async () => { refresh.resolve(detail(1)); });
    expect(note()).toHaveValue("saved note");
    await act(async () => { callback.resolve(); });
  });
});

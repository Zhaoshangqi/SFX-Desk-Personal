import { expect, it, vi } from "vitest";
import { invoke } from "@tauri-apps/api/core";
import { desktopApi } from "./backend";
import { open } from "@tauri-apps/plugin-dialog";
import { fireEvent } from "@testing-library/react";

vi.mock("@tauri-apps/api/core", () => ({ invoke: vi.fn(), convertFileSrc: vi.fn() }));
vi.mock("@tauri-apps/plugin-dialog", () => ({ open: vi.fn() }));

it("reads import capability from native product info without a worker request", async () => {
  const info = { supports_soundseeker_import: false };
  vi.mocked(invoke).mockResolvedValueOnce(info);
  await expect(desktopApi.productInfo!()).resolves.toEqual(info);
  expect(invoke).toHaveBeenLastCalledWith("get_product_info");
});

it("reads startup rows directly without starting the Python worker", async () => {
  vi.mocked(invoke).mockResolvedValueOnce(null);
  await expect(desktopApi.startupCatalog!()).resolves.toBeNull();
  expect(invoke).toHaveBeenLastCalledWith("read_startup_catalog");
});

it("opens the native quick search from the main window without depending on the worker", async () => {
  vi.mocked(invoke).mockResolvedValueOnce(undefined);
  await expect(desktopApi.openQuickSearch!()).resolves.toBeUndefined();
  expect(invoke).toHaveBeenLastCalledWith("open_quick_search");
  vi.mocked(invoke).mockRejectedValueOnce({ code: "operation_failed", message: "Window could not be opened" });
  await expect(desktopApi.openQuickSearch!()).rejects.toThrow("Window could not be opened");
});

it("loads workspace settings through the native startup bridge", async () => {
  const state = { activeId: null, workspaces: [] };
  vi.mocked(invoke).mockResolvedValueOnce(state);
  await expect(desktopApi.request!("list_workspaces")).resolves.toEqual(state);
  expect(invoke).toHaveBeenLastCalledWith("list_library_workspaces");
});

it("retains a native clip-transfer failure message", async () => {
  vi.mocked(invoke).mockRejectedValueOnce({ code: "operation", message: "Native clipboard unavailable" });
  await expect(desktopApi.transferClip!("clip-token", true)).rejects.toBeInstanceOf(Error);
});

it("preserves the native source error when a file cannot be revealed", async () => {
  vi.mocked(invoke).mockRejectedValueOnce({
    code: "source_unavailable",
    message: "Source unavailable; the index was kept",
    retryable: true,
  });
  const reveal = desktopApi.revealFile!(4);
  await expect(reveal).rejects.toBeInstanceOf(Error);
  await expect(reveal).rejects.toMatchObject({
    code: "source_unavailable",
    message: "Source unavailable; the index was kept",
  });
  expect(invoke).toHaveBeenLastCalledWith("reveal_file", { fileId: 4 });
});

it("selects a single supported external audio path without uploading bytes", async () => {
  vi.mocked(open).mockResolvedValueOnce("E:\\reference.wav");
  expect(await desktopApi.chooseReference!()).toBe("E:\\reference.wav");
  expect(open).toHaveBeenLastCalledWith(expect.objectContaining({ multiple: false, filters: [{ name: "参考音频（最多30MiB）", extensions: ["wav", "mp3", "flac", "aif", "aiff", "ogg"] }] }));
  vi.mocked(open).mockResolvedValueOnce(null);
  expect(await desktopApi.chooseReference!()).toBeNull();
});

it.each([
  [desktopApi.chooseDiagnosticDirectory!, { directory: true, multiple: false, title: "选择诊断导出目录（非 C 盘）" }],
  [desktopApi.chooseExport!, { directory: true, multiple: false, title: "选择导出目录" }],
  [desktopApi.chooseLibrary, { directory: true, multiple: false, title: "选择本地音效素材库" }],
  [desktopApi.chooseBackup!, { multiple: false, title: "选择个人记录备份", filters: [{ name: "SFX Desk 个人备份", extensions: ["sfxbackup"] }] }],
] as const)("preserves the options and outcome of each single-path dialog", async (choose, options) => {
  vi.mocked(open).mockResolvedValueOnce("E:\\picked");
  await expect(choose()).resolves.toBe("E:\\picked");
  expect(open).toHaveBeenLastCalledWith(options);

  vi.mocked(open).mockResolvedValueOnce(null);
  await expect(choose()).resolves.toBeNull();

  const failure = new Error("Dialog unavailable");
  vi.mocked(open).mockRejectedValueOnce(failure);
  await expect(choose()).rejects.toBe(failure);
});

it("routes file and clip drags through the same cancellable native intent adapter", async () => {
  let finish!: (value: unknown) => void;
  vi.mocked(invoke).mockImplementation((method) => method === "create_transfer_intent" ? Promise.resolve({ id: crypto.randomUUID() }) : method === "transfer_files" ? new Promise((resolve) => { finish = resolve; }) : Promise.resolve(undefined));
  const pending = desktopApi.transferFiles!([2], false);
  await Promise.resolve();
  const parameters = vi.mocked(invoke).mock.calls.at(-1)![1] as Record<string, unknown>;
  expect(parameters.dragIntent).toEqual({ id: expect.any(String) });
  fireEvent.pointerUp(window);
  expect(invoke).toHaveBeenLastCalledWith("cancel_transfer_intent", { intent: parameters.dragIntent });
  await expect(desktopApi.transferClip!("other", false)).resolves.toEqual({ status: "not_started", effect: 0 });
  finish({ status: "not_started", effect: 0 });
  await pending;
});

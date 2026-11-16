import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import BackupPanel from "./BackupPanel";
import type { DesktopApi } from "./lib/backend";

function fixture(canRestore = true) {
  const request = vi.fn(async (method: string) => {
    if (method === "preview_personal_restore") return { token: "preview-1", mode: "merge", canRestore, missingCount: canRestore ? 0 : 1, missing: canRestore ? [] : [{ kind: "file", path: "Z:\\missing.wav", reason: "未入库" }], counts: { favorites: 2 }, currentCounts: { favorites: 1 }, conflicts: { favorites: 1 }, libraries: [], targetLibraries: [] };
    if (method === "restore_personal_backup") return { recoveryPath: "E:\\backups\\before.sfxbackup", alreadyApplied: false };
    if (method === "export_personal_backup") return { path: "E:\\backups\\personal.sfxbackup", bytes: 100 };
    return {};
  });
  const api = { request } as unknown as DesktopApi;
  const changed = vi.fn().mockResolvedValue(undefined);
  render(<BackupPanel api={api} onChanged={changed} />);
  return { request, changed, user: userEvent.setup() };
}

it("requires a fresh preview and explicit confirmation before any restore", async () => {
  const { request, changed, user } = fixture();
  await user.click(screen.getByText("个人记录备份与恢复"));
  await user.type(screen.getByLabelText("恢复文件路径"), "E:\\backups\\personal.sfxbackup");
  expect(screen.queryByRole("button", { name: "确认执行恢复" })).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "预览恢复" }));
  expect(await screen.findByRole("button", { name: "确认执行恢复" })).toBeDisabled();
  expect(request.mock.calls.some(([method]) => method === "restore_personal_backup")).toBe(false);
  await user.click(screen.getByLabelText("我已检查恢复方式、冲突与素材匹配"));
  await user.click(screen.getByRole("button", { name: "确认执行恢复" }));
  await waitFor(() => expect(request).toHaveBeenCalledWith("restore_personal_backup", { token: "preview-1", confirmed: true }));
  expect(changed).toHaveBeenCalledOnce();
  expect(await screen.findByText(/before\.sfxbackup/)).toBeVisible();
});

it("invalidates the preview when the mode changes and blocks missing references", async () => {
  const { request, user } = fixture(false);
  await user.click(screen.getByText("个人记录备份与恢复"));
  await user.type(screen.getByLabelText("恢复文件路径"), "E:\\backup.sfxbackup");
  await user.click(screen.getByRole("button", { name: "预览恢复" }));
  expect(await screen.findByText(/missing\.wav/)).toBeVisible();
  await user.click(screen.getByLabelText("我已检查恢复方式、冲突与素材匹配"));
  expect(screen.getByRole("button", { name: "确认执行恢复" })).toBeDisabled();
  await user.selectOptions(screen.getByLabelText("恢复方式"), "replace");
  expect(screen.queryByRole("button", { name: "确认执行恢复" })).not.toBeInTheDocument();
  expect(request.mock.calls.some(([method]) => method === "restore_personal_backup")).toBe(false);
});

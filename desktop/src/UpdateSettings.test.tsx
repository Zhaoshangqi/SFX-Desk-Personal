import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { type UpdateClient, UpdateSettings } from "./UpdateSettings";

const nativeDialog = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, "showModal");
beforeEach(() => {
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", { configurable: true, value(this: HTMLDialogElement) {
    this.open = true;
  } });
});
afterEach(() => {
  if (nativeDialog) Object.defineProperty(HTMLDialogElement.prototype, "showModal", nativeDialog);
  else Reflect.deleteProperty(HTMLDialogElement.prototype, "showModal");
  vi.restoreAllMocks();
});

function updater(): UpdateClient {
  return {
    version: vi.fn(async () => "0.1.41"),
    check: vi.fn(async () => ({ current: "0.1.41", state: "available" as const, version: "0.1.42", notes: "Test release", bytes: 1048576 })),
    download: vi.fn(async (progress) => { progress({ bytes: 1048576, total: 1048576 }); }),
    restart: vi.fn(async () => {}),
  };
}

it("checks and downloads without closing the app, then saves before restarting", async () => {
  const client = updater();
  const beforeRestart = vi.fn(async () => {});
  const { rerender } = render(<UpdateSettings client={client} canRestart={false} beforeRestart={beforeRestart} />);
  fireEvent.click(screen.getByRole("button", { name: "关于和更新" }));
  expect(client.check).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "检查更新" }));
  fireEvent.click(await screen.findByRole("button", { name: "下载更新" }));
  const restart = await screen.findByRole("button", { name: "更新并重启" });
  expect(restart).toBeDisabled();
  expect(client.restart).not.toHaveBeenCalled();
  rerender(<UpdateSettings client={client} canRestart beforeRestart={beforeRestart} />);
  fireEvent.click(restart);
  await waitFor(() => expect(client.restart).toHaveBeenCalledTimes(1));
  expect(beforeRestart.mock.invocationCallOrder[0]).toBeLessThan(vi.mocked(client.restart).mock.invocationCallOrder[0]);
});

it("does not restart if saving the project fails", async () => {
  const client = updater();
  const beforeRestart = vi.fn(async () => { throw new Error("保存失败"); });
  render(<UpdateSettings client={client} canRestart beforeRestart={beforeRestart} />);
  fireEvent.click(screen.getByRole("button", { name: "关于和更新" }));
  fireEvent.click(screen.getByRole("button", { name: "检查更新" }));
  fireEvent.click(await screen.findByRole("button", { name: "下载更新" }));
  fireEvent.click(await screen.findByRole("button", { name: "更新并重启" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("保存失败");
  expect(client.restart).not.toHaveBeenCalled();
});

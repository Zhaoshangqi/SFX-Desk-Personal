import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { type UpdateClient, UpdateSettings } from "./UpdateSettings";

const nativeDialog = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, "showModal");
beforeEach(() => {
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", { configurable: true, value(this: HTMLDialogElement) {
    this.open = true;
  } });
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.useRealTimers();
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

const startupDelay = 3_000;
const reminderDelay = 60 * 60 * 1000;
const flush = () => act(async () => {});
const advance = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
const notification = () => screen.getByRole("complementary", { name: "发现新版本 0.1.42" });
const queryNotification = () => screen.queryByRole("complementary", { name: /发现新版本/ });

it("checks after three seconds and detects releases within the next five-minute poll", async () => {
  vi.useFakeTimers();
  const client = updater();
  vi.mocked(client.check).mockResolvedValueOnce({ current: "0.1.41", state: "current" });
  render(<UpdateSettings client={client} canRestart beforeRestart={async () => {}} />);
  await advance(2_999);
  expect(client.check).not.toHaveBeenCalled();
  await advance(1);
  expect(client.check).toHaveBeenCalledTimes(1);
  await advance(5 * 60_000 - 3_000);
  expect(client.check).toHaveBeenCalledTimes(2);
  expect(notification()).toBeVisible();
});

it("retries a failed background check quietly after thirty seconds", async () => {
  vi.useFakeTimers();
  const client = updater();
  vi.mocked(client.check).mockRejectedValueOnce(new Error("Temporary connection failure"));
  render(<UpdateSettings client={client} canRestart beforeRestart={async () => {}} />);
  await advance(3_000);
  expect(client.check).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  await advance(29_999);
  expect(client.check).toHaveBeenCalledTimes(1);
  await advance(1);
  expect(client.check).toHaveBeenCalledTimes(2);
  expect(notification()).toBeVisible();
});

it("checks after returning to the foreground but coalesces frequent focus and visibility events", async () => {
  vi.useFakeTimers();
  const client = updater();
  vi.mocked(client.check).mockResolvedValue({ current: "0.1.41", state: "current" });
  vi.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
  render(<UpdateSettings client={client} canRestart beforeRestart={async () => {}} />);
  await advance(10_000);
  fireEvent.focus(window);
  await advance(1_000);
  expect(client.check).toHaveBeenCalledTimes(1);
  await advance(60_000);
  fireEvent.focus(window);
  fireEvent(document, new Event("visibilitychange"));
  await advance(1_000);
  fireEvent.focus(window);
  await advance(1_000);
  expect(client.check).toHaveBeenCalledTimes(2);
});

it("does not hide a newer release behind the previous version's one-hour reminder", async () => {
  vi.useFakeTimers();
  const client = updater();
  render(<UpdateSettings client={client} canRestart beforeRestart={async () => {}} />);
  await advance(10_000);
  fireEvent.click(within(notification()).getByRole("button", { name: "稍后提醒我" }));
  vi.mocked(client.check).mockResolvedValueOnce({ current: "0.1.41", state: "available", version: "0.1.43" });
  await advance(5 * 60_000 - 10_000);
  expect(screen.getByRole("complementary", { name: "发现新版本 0.1.43" })).toBeVisible();
});

it("refreshes an ignored notice without hiding it during the check or competing with an in-flight check", async () => {
  vi.useFakeTimers();
  const client = updater();
  let finish = (_result: Awaited<ReturnType<UpdateClient["check"]>>) => {};
  render(<UpdateSettings client={client} canRestart beforeRestart={async () => {}} />);
  await advance(3_000);
  vi.mocked(client.check).mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
  await advance(5 * 60_000 - 3_000);
  expect(client.check).toHaveBeenCalledTimes(2);
  expect(notification()).toBeVisible();
  expect(within(notification()).getByRole("button", { name: "安装并重启" })).toBeDisabled();
  fireEvent.focus(window);
  fireEvent(window, new Event("online"));
  await advance(3_000);
  expect(client.check).toHaveBeenCalledTimes(2);
  await act(async () => finish({ current: "0.1.41", state: "available", version: "0.1.43" }));
  expect(screen.getByRole("complementary", { name: "发现新版本 0.1.43" })).toBeVisible();
});

it("keeps an existing offer usable when a background refresh fails", async () => {
  vi.useFakeTimers();
  const client = updater();
  render(<UpdateSettings client={client} canRestart beforeRestart={async () => {}} />);
  await advance(3_000);
  vi.mocked(client.check).mockRejectedValueOnce(new Error("Offline"));
  await advance(5 * 60_000 - 3_000);
  expect(within(notification()).getByRole("button", { name: "安装并重启" })).toBeEnabled();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  fireEvent.click(within(notification()).getByRole("button", { name: "安装并重启" }));
  await flush();
  expect(client.download).toHaveBeenCalledTimes(1);
});

it("shows release notes without interrupting focus or starting a download", async () => {
  vi.useFakeTimers();
  const client = updater();
  render(<UpdateSettings client={client} canRestart beforeRestart={async () => {}} />);
  const about = screen.getByRole("button", { name: "关于和更新" });
  about.focus();
  await advance(startupDelay);
  expect(client.check).toHaveBeenCalledTimes(1);
  expect(about).toHaveFocus();
  expect(within(notification()).getByText("Test release")).toBeVisible();
  expect(within(notification()).getByRole("button", { name: "安装并重启" })).toBeEnabled();
  expect(within(notification()).getByRole("button", { name: "稍后提醒我" })).toBeEnabled();
  expect(client.download).not.toHaveBeenCalled();
  expect(client.restart).not.toHaveBeenCalled();
});

it("snoozes the same version for one hour across app restarts", async () => {
  vi.useFakeTimers();
  const client = updater();
  const view = <UpdateSettings client={client} canRestart beforeRestart={async () => {}} />;
  const firstRun = render(view);
  await advance(startupDelay);
  fireEvent.click(within(notification()).getByRole("button", { name: "稍后提醒我" }));
  expect(queryNotification()).not.toBeInTheDocument();
  firstRun.unmount();
  render(view);
  await advance(reminderDelay - 1);
  expect(queryNotification()).not.toBeInTheDocument();
  await advance(1);
  expect(notification()).toBeVisible();
  expect(client.download).not.toHaveBeenCalled();
});

it("only snoozes the dismissed version", async () => {
  vi.useFakeTimers();
  const client = updater();
  const view = <UpdateSettings client={client} canRestart beforeRestart={async () => {}} />;
  const firstRun = render(view);
  await advance(startupDelay);
  fireEvent.click(within(notification()).getByRole("button", { name: "稍后提醒我" }));
  firstRun.unmount();
  vi.mocked(client.check).mockResolvedValueOnce({ current: "0.1.41", state: "available", version: "0.1.43" });
  render(view);
  await advance(startupDelay);
  expect(screen.getByRole("complementary", { name: "发现新版本 0.1.43" })).toBeVisible();
});

it("does not notify about versions without a compatible patch", async () => {
  vi.useFakeTimers();
  const client = updater();
  vi.mocked(client.check).mockResolvedValue({ current: "0.1.41", state: "manual", version: "0.1.43" });
  render(<UpdateSettings client={client} canRestart beforeRestart={async () => {}} />);
  await advance(startupDelay);
  expect(queryNotification()).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "关于和更新" }));
  expect(screen.getByRole("status")).toHaveTextContent("没有可用的直达补丁");
});

it("installs in one click, saving only after the verified download", async () => {
  vi.useFakeTimers();
  const client = updater();
  const beforeRestart = vi.fn(async () => {});
  let finishDownload = () => {};
  vi.mocked(client.download).mockImplementation(() => new Promise<void>((resolve) => { finishDownload = resolve; }));
  render(<UpdateSettings client={client} canRestart beforeRestart={beforeRestart} />);
  await advance(startupDelay);
  fireEvent.click(within(notification()).getByRole("button", { name: "安装并重启" }));
  expect(client.download).toHaveBeenCalledTimes(1);
  expect(within(notification()).getByRole("progressbar")).toBeVisible();
  expect(beforeRestart).not.toHaveBeenCalled();
  expect(client.restart).not.toHaveBeenCalled();
  await act(async () => { finishDownload(); });
  expect(beforeRestart).toHaveBeenCalledTimes(1);
  expect(client.restart).toHaveBeenCalledTimes(1);
  expect(beforeRestart.mock.invocationCallOrder[0]).toBeLessThan(vi.mocked(client.restart).mock.invocationCallOrder[0]);
});

it("keeps the downloaded patch ready if a task starts during installation", async () => {
  vi.useFakeTimers();
  const client = updater();
  let finishDownload = () => {};
  vi.mocked(client.download).mockImplementation(() => new Promise<void>((resolve) => { finishDownload = resolve; }));
  const originalSave = vi.fn(async () => {});
  const latestSave = vi.fn(async () => {});
  const view = render(<UpdateSettings client={client} canRestart beforeRestart={originalSave} />);
  await advance(startupDelay);
  fireEvent.click(within(notification()).getByRole("button", { name: "安装并重启" }));
  view.rerender(<UpdateSettings client={client} canRestart={false} beforeRestart={latestSave} />);
  await act(async () => { finishDownload(); });
  expect(within(notification()).getByRole("button", { name: "安装并重启" })).toBeDisabled();
  expect(client.restart).not.toHaveBeenCalled();
  expect(originalSave).not.toHaveBeenCalled();
  view.rerender(<UpdateSettings client={client} canRestart beforeRestart={latestSave} />);
  expect(client.restart).not.toHaveBeenCalled();
  fireEvent.click(within(notification()).getByRole("button", { name: "安装并重启" }));
  await flush();
  expect(client.download).toHaveBeenCalledTimes(1);
  expect(latestSave).toHaveBeenCalledTimes(1);
  expect(client.restart).toHaveBeenCalledTimes(1);
});

it("does not launch the installer if saving fails, and retries without downloading again", async () => {
  vi.useFakeTimers();
  const client = updater();
  const beforeRestart = vi.fn(async () => {}).mockRejectedValueOnce(new Error("保存失败"));
  render(<UpdateSettings client={client} canRestart beforeRestart={beforeRestart} />);
  await advance(startupDelay);
  const install = within(notification()).getByRole("button", { name: "安装并重启" });
  fireEvent.click(install);
  await flush();
  expect(within(notification()).getByRole("alert")).toHaveTextContent("保存失败");
  expect(client.restart).not.toHaveBeenCalled();
  fireEvent.click(install);
  await flush();
  expect(client.download).toHaveBeenCalledTimes(1);
  expect(client.restart).toHaveBeenCalledTimes(1);
});

it("shares the update check with the manual dialog and does not alert on a background failure", async () => {
  vi.useFakeTimers();
  const client = updater();
  vi.mocked(client.check).mockRejectedValueOnce(new Error("Offline"));
  render(<UpdateSettings client={client} canRestart beforeRestart={async () => {}} />);
  await advance(startupDelay);
  expect(queryNotification()).not.toBeInTheDocument();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "关于和更新" }));
  await advance(reminderDelay);
  expect(client.check).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole("button", { name: "检查更新" }));
  await flush();
  expect(client.check).toHaveBeenCalledTimes(2);
  expect(screen.getByRole("button", { name: "下载更新" })).toBeEnabled();
  expect(queryNotification()).not.toBeInTheDocument();
});

it("checks once after a burst of reconnect events without waiting for the next poll", async () => {
  vi.useFakeTimers();
  const client = updater();
  vi.mocked(client.check).mockRejectedValueOnce(new Error("Offline"));
  render(<UpdateSettings client={client} canRestart beforeRestart={async () => {}} />);
  await advance(startupDelay);
  expect(client.check).toHaveBeenCalledTimes(1);
  expect(queryNotification()).not.toBeInTheDocument();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  for (let i = 0; i < 3; i++) {
    fireEvent(window, new Event("online"));
    await advance(500);
  }
  expect(client.check).toHaveBeenCalledTimes(1);
  await advance(2_500);
  expect(client.check).toHaveBeenCalledTimes(2);
  expect(notification()).toBeVisible();
  expect(client.download).not.toHaveBeenCalled();
});

it("does not schedule a competing check while an update is downloading", async () => {
  vi.useFakeTimers();
  const client = updater();
  let finishDownload = () => {};
  vi.mocked(client.download).mockImplementation(() => new Promise<void>((resolve) => { finishDownload = resolve; }));
  render(<UpdateSettings client={client} canRestart={false} beforeRestart={async () => {}} />);
  await advance(startupDelay);
  fireEvent.click(within(notification()).getByRole("button", { name: "安装并重启" }));
  fireEvent(window, new Event("online"));
  await advance(3_000);
  expect(client.check).toHaveBeenCalledTimes(1);
  expect(client.restart).not.toHaveBeenCalled();
  await act(async () => { finishDownload(); });
  expect(within(notification()).getByRole("button", { name: "安装并重启" })).toBeDisabled();
});

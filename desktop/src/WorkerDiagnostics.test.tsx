import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import WorkerDiagnostics from "./WorkerDiagnostics";
import type { DesktopApi } from "./lib/backend";

afterEach(cleanup);

const report = { schemaVersion: 1, worker: { state: "unavailable", recentStarts: 0, restartLimited: false, runtimeAvailable: false, currentFailureCode: "worker_runtime_missing", lastFailureCode: null }, lifecycle: { state: "missing", truncated: false, events: [] } };
function fixture() {
  return {
    request: vi.fn(() => Promise.reject(new Error("worker unavailable"))),
    diagnostics: vi.fn(async () => report),
    chooseDiagnosticDirectory: vi.fn(async (): Promise<string | null> => "E:/reports"),
    exportDiagnostics: vi.fn(async () => ({ path: "E:/reports/diagnostic.json", bytes: 1024 })),
  };
}

it("refreshes and exports through native commands while the worker is unavailable", async () => {
  const api = fixture();
  render(<WorkerDiagnostics api={api as unknown as DesktopApi} />);
  await screen.findByText("后台运行文件缺失");
  fireEvent.click(screen.getByRole("button", { name: "导出诊断" }));
  await screen.findByText(/E:\/reports\/diagnostic.json/);
  expect(api.exportDiagnostics).toHaveBeenCalledWith("E:/reports");
  expect(api.request).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "刷新后台诊断" }));
  await waitFor(() => expect(api.diagnostics).toHaveBeenCalledTimes(2));
});

it("cancelling the directory chooser does not export or announce success", async () => {
  const api = fixture();
  api.chooseDiagnosticDirectory.mockResolvedValue(null);
  render(<WorkerDiagnostics api={api as unknown as DesktopApi} />);
  await screen.findByText("后台运行文件缺失");
  fireEvent.click(screen.getByRole("button", { name: "导出诊断" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "导出诊断" })).toBeEnabled());
  expect(api.exportDiagnostics).not.toHaveBeenCalled();
  expect(screen.queryByText(/已导出/)).not.toBeInTheDocument();
});

it("shows structured export errors and retains the last read status", async () => {
  const api = fixture();
  api.exportDiagnostics.mockRejectedValue({ code: "operation_failed", message: "请选择非 C 盘目录" });
  render(<WorkerDiagnostics api={api as unknown as DesktopApi} />);
  await screen.findByText("后台运行文件缺失");
  fireEvent.click(screen.getByRole("button", { name: "导出诊断" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("请选择非 C 盘目录");
  expect(screen.getByText("后台运行文件缺失")).toBeVisible();
  expect(screen.queryByText(/已导出/)).not.toBeInTheDocument();
});

it("prevents duplicate export submissions while a directory chooser is pending", async () => {
  const api = fixture();
  api.chooseDiagnosticDirectory.mockReturnValue(new Promise(() => {}));
  render(<WorkerDiagnostics api={api as unknown as DesktopApi} />);
  await screen.findByText("后台运行文件缺失");
  const button = screen.getByRole("button", { name: "导出诊断" });
  fireEvent.click(button);
  fireEvent.click(button);
  expect(api.chooseDiagnosticDirectory).toHaveBeenCalledTimes(1);
  expect(button).toBeDisabled();
});

it("does not export after leaving the panel while the chooser is pending", async () => {
  const api = fixture();
  let resolve!: (directory: string) => void;
  api.chooseDiagnosticDirectory.mockReturnValue(new Promise<string>((done) => { resolve = done; }));
  const view = render(<WorkerDiagnostics api={api as unknown as DesktopApi} />);
  await screen.findByText("后台运行文件缺失");
  fireEvent.click(screen.getByRole("button", { name: "导出诊断" }));
  view.unmount();
  await act(async () => { resolve("E:/reports"); });
  expect(api.exportDiagnostics).not.toHaveBeenCalled();
});

it("retains the last known worker state when a native refresh fails", async () => {
  const api = fixture();
  render(<WorkerDiagnostics api={api as unknown as DesktopApi} />);
  await screen.findByText("后台运行文件缺失");
  api.diagnostics.mockRejectedValueOnce({ message: "诊断读取失败" });
  fireEvent.click(screen.getByRole("button", { name: "刷新后台诊断" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("诊断读取失败");
  expect(screen.getByText("后台运行文件缺失")).toBeVisible();
});

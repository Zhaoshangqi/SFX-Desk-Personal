import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import Studio from "../src/Studio";
import SearchTree from "../src/SearchTree";
import type { SearchNode } from "../src/search-model";
import { createLayer, createProject } from "../src/studio-model";
import type { AudioFileRecord } from "../src/contracts";
import type { DesktopApi } from "../src/lib/backend";

const native = vi.hoisted(() => ({ handler: null as null | ((event: { preventDefault(): void }) => Promise<void>), destroy: vi.fn(), unlisten: vi.fn(), register: vi.fn() }));
vi.mock("@tauri-apps/api/core", () => ({ isTauri: () => true }));
vi.mock("@tauri-apps/api/window", () => ({ getCurrentWindow: () => ({
  onCloseRequested: native.register,
  destroy: native.destroy,
}) }));

beforeEach(() => {
  native.handler = null;
  native.destroy.mockReset().mockResolvedValue(undefined);
  native.register.mockReset().mockImplementation(async (handler) => { native.handler = handler; return native.unlisten; });
  vi.useFakeTimers();
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks(); });

function fixture(history: unknown[] = []) {
  const project = { ...createProject(), name: "Project A" };
  const request = vi.fn(async (method: string, params?: Record<string, unknown>) => {
    if (method === "list_projects") return [{ id: "A", name: project.name, revision: 1 }];
    if (method === "load_project") return { id: "A", project, revision: 1 };
    if (method === "render_history") return history;
    if (method === "effect_presets") return [];
    if (method === "save_project") return { id: "A", project: params?.project, revision: 2 };
    throw new Error(method);
  });
  const api = { request, toAssetUrl: (path: string) => path } as unknown as DesktopApi;
  return { api, request, project };
}

it("editing stays disabled until the native close listener is ready", async () => {
  let ready!: (stop: () => void) => void;
  native.register.mockImplementationOnce((handler) => { native.handler = handler; return new Promise((resolve) => { ready = resolve; }); });
  const { api } = fixture();
  await act(async () => { render(<Studio api={api} visible addition={{ sequence: 0, files: [] }} />); });
  expect(screen.getByLabelText("项目名称")).toBeDisabled();
  expect(screen.getByRole("region", { name: "效果与分层" })).toHaveAttribute("data-close-guard", "pending");
  await act(async () => { ready(native.unlisten); });
  expect(screen.getByLabelText("项目名称")).toBeEnabled();
});

it("listener registration failure stays read-only and can be retried", async () => {
  native.register.mockRejectedValueOnce(new Error("listen denied"));
  const { api } = fixture();
  await act(async () => { render(<Studio api={api} visible addition={{ sequence: 0, files: [] }} />); });
  expect(screen.getByLabelText("项目名称")).toBeDisabled();
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "重试关闭保护" })); });
  expect(screen.getByLabelText("项目名称")).toBeEnabled();
  expect(native.destroy).not.toHaveBeenCalled();
});

it("close waits for an in-flight autosave then persists the newest edit with the next revision", async () => {
  const { api, request } = fixture();
  const original = request.getMockImplementation()!;
  let finish!: (value: unknown) => void;
  let delayed = true;
  request.mockImplementation(async (method, params) => {
    if (method === "save_project" && delayed) { delayed = false; return new Promise((resolve) => { finish = resolve; }); }
    return original(method, params);
  });
  await act(async () => { render(<Studio api={api} visible addition={{ sequence: 0, files: [] }} />); });
  fireEvent.change(screen.getByLabelText("项目名称"), { target: { value: "First" } });
  await act(async () => { await vi.advanceTimersByTimeAsync(750); });
  fireEvent.change(screen.getByLabelText("项目名称"), { target: { value: "Newest" } });
  let closing!: Promise<void>;
  await act(async () => { closing = native.handler!({ preventDefault: vi.fn() }); });
  expect(screen.getByLabelText("项目名称")).toBeDisabled();
  expect(native.destroy).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("项目名称"), { target: { value: "Blocked edit" } });
  await act(async () => { finish({ id: "A", revision: 2 }); await closing; });
  expect(request).toHaveBeenLastCalledWith("list_projects");
  expect(request).toHaveBeenCalledWith("save_project", expect.objectContaining({ expected_revision: 2, project: expect.objectContaining({ name: "Newest" }) }));
  expect(native.destroy).toHaveBeenCalledOnce();
});

it("close failure retains edits and offers explicit save-and-close retry even when Studio is hidden", async () => {
  const { api, request } = fixture();
  let view: ReturnType<typeof render>;
  await act(async () => { view = render(<Studio api={api} visible addition={{ sequence: 0, files: [] }} />); });
  fireEvent.change(screen.getByLabelText("项目名称"), { target: { value: "Keep me" } });
  view!.rerender(<Studio api={api} visible={false} addition={{ sequence: 0, files: [] }} />);
  request.mockRejectedValueOnce(new Error("save unavailable"));
  await act(async () => { await native.handler!({ preventDefault: vi.fn() }); });
  expect(native.destroy).not.toHaveBeenCalled();
  expect(screen.getByLabelText("项目名称")).toHaveValue("Keep me");
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "重试保存并关闭" })); });
  expect(native.destroy).toHaveBeenCalledOnce();
});

it("closing an untouched empty workspace does not create a project", async () => {
  const { api, request } = fixture();
  request.mockImplementation(async (method) => {
    if (["list_projects", "render_history", "effect_presets"].includes(method)) return [];
    throw new Error(method);
  });
  await act(async () => { render(<Studio api={api} visible addition={{ sequence: 0, files: [] }} />); });
  expect(screen.getByRole("region", { name: "效果与分层" })).toHaveAttribute("data-close-guard", "ready");
  await act(async () => { await native.handler!({ preventDefault: vi.fn() }); });
  expect(request.mock.calls.some(([method]) => method === "save_project")).toBe(false);
  expect(native.destroy).toHaveBeenCalledOnce();
});

it("project deletion requires confirmation and uses the saved revision", async () => {
  const { api, request } = fixture();
  const original = request.getMockImplementation()!;
  request.mockImplementation(async (method, params) => method === "delete_project" ? { id: "A", deleted: true } : original(method, params));
  await act(async () => { render(<Studio api={api} visible addition={{ sequence: 0, files: [] }} />); });
  fireEvent.click(screen.getByRole("button", { name: "删除项目" }));
  expect(request.mock.calls.some(([method]) => method === "delete_project")).toBe(false);
  expect(screen.getByRole("alertdialog")).toHaveTextContent("不会删除源音频或已导出音频");
  fireEvent.click(screen.getByRole("button", { name: "取消删除" }));
  expect(request.mock.calls.some(([method]) => method === "delete_project")).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "删除项目" }));
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "确认删除定义" })); });
  expect(request).toHaveBeenCalledWith("delete_project", { project_id: "A", expected_revision: 1 });
  expect(screen.getByLabelText("项目名称")).toHaveValue("未命名音效");
});

it("effect preset deletion is confirmed and revision-checked", async () => {
  const { api, request, project } = fixture();
  project.layers.push(createLayer({ id: 1, fileName: "tone.wav" } as AudioFileRecord));
  const original = request.getMockImplementation()!;
  request.mockImplementation(async (method, params) => {
    if (method === "effect_presets") return [{ name: "Warm", effects: [], revision: 3 }];
    if (method === "delete_effect_preset") return [];
    return original(method, params);
  });
  await act(async () => { render(<Studio api={api} visible addition={{ sequence: 0, files: [] }} />); });
  fireEvent.click(screen.getByText("本地效果链预设"));
  fireEvent.click(screen.getByRole("button", { name: "删除预设 Warm" }));
  expect(request.mock.calls.some(([method]) => method === "delete_effect_preset")).toBe(false);
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "确认删除定义" })); });
  expect(request).toHaveBeenCalledWith("delete_effect_preset", { name: "Warm", expected_revision: 3 });
  expect(screen.queryByRole("button", { name: "删除预设 Warm" })).not.toBeInTheDocument();
});

it("native close waits for an already submitted preset save", async () => {
  const { api, request, project } = fixture();
  project.layers.push(createLayer({ id: 1, fileName: "tone.wav" } as AudioFileRecord));
  const original = request.getMockImplementation()!;
  let finish!: (value: unknown[]) => void;
  request.mockImplementation(async (method, params) => {
    if (method === "effect_presets" && params?.name) return new Promise((resolve) => { finish = resolve; });
    return original(method, params);
  });
  await act(async () => { render(<Studio api={api} visible addition={{ sequence: 0, files: [] }} />); });
  fireEvent.click(screen.getByText("本地效果链预设"));
  fireEvent.change(screen.getByLabelText("预设名称"), { target: { value: "Warm" } });
  fireEvent.click(screen.getByRole("button", { name: "保存预设" }));
  let closing!: Promise<void>;
  await act(async () => { closing = native.handler!({ preventDefault: vi.fn() }); });
  expect(native.destroy).not.toHaveBeenCalled();
  await act(async () => { finish([]); await closing; });
  expect(native.destroy).toHaveBeenCalledOnce();
});

it("native close flushes edits before the 750ms debounce and destroys only after save", async () => {
  const { api, request } = fixture();
  let view: ReturnType<typeof render>;
  await act(async () => { view = render(<Studio api={api} visible addition={{ sequence: 0, files: [] }} />); });
  await act(async () => { await vi.advanceTimersByTimeAsync(800); });
  request.mockClear();
  fireEvent.change(screen.getByLabelText("项目名称"), { target: { value: "Unsaved change" } });
  const preventDefault = vi.fn();
  await act(async () => { await native.handler?.({ preventDefault }); });
  expect(preventDefault).toHaveBeenCalledOnce();
  expect(request).toHaveBeenCalledWith("save_project", expect.objectContaining({ project: expect.objectContaining({ name: "Unsaved change" }), expected_revision: 1 }));
  expect(native.destroy).toHaveBeenCalledOnce();
  view!.unmount();
});

it("another project's completed job never becomes the current preview", async () => {
  const job = { id: "job-B", project_id: "B", state: "running", error: null, result: null as unknown };
  const { api } = fixture([job]);
  await act(async () => { render(<Studio api={api} visible addition={{ sequence: 0, files: [] }} />); });
  expect(screen.getByLabelText("项目名称")).toHaveValue("Project A");
  job.state = "completed";
  job.result = { previewPath: "https://asset.localhost/project-B.wav", revision: 1, outputs: [] };
  await act(async () => { await vi.advanceTimersByTimeAsync(1100); });
  expect(screen.getByLabelText("项目名称")).toHaveValue("Project A");
  expect(screen.queryByLabelText("分层渲染试听")).not.toBeInTheDocument();
});

it("initial project read failure can be retried in-panel", async () => {
  const { api, request } = fixture();
  request.mockRejectedValueOnce(new Error("temporary read failure"));
  const addition = { sequence: 0, files: [] };
  let view: ReturnType<typeof render>;
  await act(async () => { view = render(<Studio api={api} visible addition={addition} />); });
  expect(screen.getByRole("button", { name: "新建项目" })).toBeDisabled();
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "重试载入" })); });
  expect(screen.getByRole("button", { name: "新建项目" })).toBeEnabled();
  expect(request.mock.calls.filter(([method]) => method === "list_projects")).toHaveLength(2);
});

it("IME confirmation Enter does not save a history title", () => {
  const node: SearchNode = { id: "root", parentId: null, title: "root", collapsed: false, offset: 0, total: 2,
    selectedId: null, scrollTop: 0, createdAt: "2026-09-28", updatedAt: "2026-09-28", key: "root", sessionId: "session",
    options: { query: "root", mode: "keyword", sort: "name", filters: {} } };
  const onUpdate = vi.fn();
  render(<SearchTree state={{ status: "supported", error: null, nodes: [node] }} activeId="root" searching={false}
    onUpdate={onUpdate} onRestore={vi.fn()} onRefresh={vi.fn()} onRetry={vi.fn()} onReload={vi.fn()} onDelete={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "重命名搜索 root" }));
  const input = screen.getByLabelText("搜索节点名称 root");
  fireEvent.change(input, { target: { value: "弓箭" } });
  fireEvent.keyDown(input, { key: "Enter", isComposing: true, keyCode: 229 });
  expect(onUpdate).not.toHaveBeenCalled();
  expect(screen.getByLabelText("搜索节点名称 root")).toBeInTheDocument();
  fireEvent.keyDown(input, { key: "Enter", isComposing: false });
  expect(onUpdate).toHaveBeenCalledWith("root", { title: "弓箭" });
});

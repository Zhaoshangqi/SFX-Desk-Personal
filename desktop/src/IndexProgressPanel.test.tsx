import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import IndexProgressPanel from "./IndexProgressPanel";
import type { IndexJob, StatusRefresh } from "./status-controller";
import progressCss from "./styles/index-progress.css?raw";

const library = { id: "library", name: "Metal", rootPath: "E:\\fixtures\\metal", status: "ready", fileCount: 10, failedCount: 0 };
function job(state = "indexing"): IndexJob {
  return {
    id: "scan", state, total: 10, completed: 2, failed: 0, current_path: "E:\\fixtures\\metal\\door.wav", error: "",
    library_name: library.name, library_root: library.rootPath,
    progress: {
      version: 1, runId: "first", stage: "metadata", discovered: 10, discoveryComplete: true,
      metadata: { total: 10, processed: 6, extracted: 2, empty: 1, unsupported: 1, failed: 1, reused: 1, description: 2, keywords: 1 },
      vectors: { total: 10, processed: 3, written: 1, reused: 1, failed: 1 },
      ucs: { total: 10, processed: 2, written: 1, reused: 1, failed: 0 },
      recentErrors: [{ path: "E:\\fixtures\\bad.wav", stage: "metadata", message: "fixture decoding failure" }], updatedAt: "2026-09-10T00:00:00Z",
    },
  };
}
function deferred() {
  let resolve!: () => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<void>((accept, fail) => { resolve = accept; reject = fail; });
  return { promise, resolve, reject };
}
function props(jobs = [job()]) {
  return { presentation: "page" as const, jobs, libraries: [library], refresh: { state: "idle", jobIds: [] } as StatusRefresh, onControl: vi.fn().mockResolvedValue(undefined), onScan: vi.fn().mockResolvedValue(undefined), onRefresh: vi.fn().mockResolvedValue(undefined) };
}
function page() { return screen.getByRole("region", { name: "后台索引任务" }); }
const flush = async () => { await act(async () => {}); };
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it("shows an unstarted scan without invented unknown counters", () => {
  render(<IndexProgressPanel {...props([])} />);
  expect(screen.getByLabelText("索引进度摘要")).toHaveTextContent("未开始扫描");
  expect(screen.getByLabelText("索引进度摘要")).not.toHaveTextContent(/未知|待确认|等待刷新/);
  expect(screen.queryByLabelText("提取文件信息计数")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("生成向量计数")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("UCS 分类计数")).not.toBeInTheDocument();
});

it("removes cancelled tasks including errors and history while preserving the library", () => {
  render(<IndexProgressPanel {...props([job("cancelled")])} />);
  expect(screen.queryByRole("article")).not.toBeInTheDocument();
  expect(screen.queryByRole("group", { name: "历史任务" })).not.toBeInTheDocument();
  expect(screen.queryByText("fixture decoding failure")).not.toBeInTheDocument();
  expect(screen.getByLabelText("索引进度摘要")).toHaveTextContent("暂无后台索引任务");
  expect(screen.getByLabelText("索引进度摘要")).not.toHaveTextContent("任务有失败");
  expect(screen.getByRole("button", { name: "补齐信息 / 增量扫描 Metal" })).toBeEnabled();
});

it("keeps cancelling visible until the backend acknowledges cancellation", () => {
  const initial = props([job("cancelling")]);
  const view = render(<IndexProgressPanel {...initial} />);
  expect(screen.getByRole("article", { name: "索引任务 Metal" })).toBeVisible();
  view.rerender(<IndexProgressPanel {...initial} jobs={[job("cancelled")]} />);
  expect(screen.queryByRole("article")).not.toBeInTheDocument();
});

it("excludes cancelled tasks from summary counts and latest completed selection", () => {
  const completed = { ...job("completed"), id: "done", library_name: "Done", progress: undefined };
  render(<IndexProgressPanel {...props([job("cancelled"), completed])} />);
  expect(screen.getByRole("article", { name: "索引任务 Done" })).toBeVisible();
  const summary = screen.getByLabelText("索引进度摘要");
  expect(summary).toHaveTextContent("Done");
  expect(summary).not.toHaveTextContent("Metal");
  expect(summary).not.toHaveTextContent("共 2 个任务");
  expect(summary).not.toHaveTextContent("任务有失败");
});

it("cancels an active scan without starting another scan", async () => {
  const initial = props();
  render(<IndexProgressPanel {...initial} />);
  fireEvent.click(screen.getByRole("button", { name: "取消扫描 Metal" }));
  await flush();
  expect(initial.onControl).toHaveBeenCalledWith("scan", "cancel");
  expect(initial.onScan).not.toHaveBeenCalled();
});

it("requires confirmation before removing a library and never removes on dismissal", async () => {
  const onRemove = vi.fn().mockResolvedValue(undefined);
  render(<IndexProgressPanel {...props()} onRemove={onRemove} />);
  fireEvent.click(screen.getByRole("button", { name: "移除音效库 Metal" }));
  expect(screen.getByText(/不会删除硬盘上的原始音频/)).toBeVisible();
  expect(onRemove).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "保留音效库 Metal" }));
  expect(onRemove).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "移除音效库 Metal" }));
  fireEvent.click(screen.getByRole("button", { name: "确认移除 Metal" }));
  await flush();
  expect(onRemove).toHaveBeenCalledExactlyOnceWith(library);
});

it("prevents duplicate removals and keeps a failed confirmation retryable", async () => {
  const pending = deferred();
  const onRemove = vi.fn().mockReturnValue(pending.promise);
  render(<IndexProgressPanel {...props()} onRemove={onRemove} />);
  fireEvent.click(screen.getByRole("button", { name: "移除音效库 Metal" }));
  const confirm = screen.getByRole("button", { name: "确认移除 Metal" });
  fireEvent.click(confirm); fireEvent.click(confirm);
  expect(confirm).toBeDisabled();
  expect(onRemove).toHaveBeenCalledTimes(1);
  await act(async () => { pending.reject(new Error("扫描正在停止")); });
  expect(screen.getByRole("alert")).toHaveTextContent("扫描正在停止");
  expect(confirm).toBeEnabled();
});


describe("visible index summary", () => {
  it.each([undefined, "summary"] as const)("always shows every processed/total count with presentation=%s", (presentation) => {
    render(<IndexProgressPanel {...props()} presentation={presentation} />);
    const summary = screen.getByLabelText("索引进度摘要");
    expect(summary).toBeVisible();
    expect(within(summary).getByLabelText("提取文件信息计数")).toHaveTextContent("提取 6 / 10");
    expect(within(summary).getByLabelText("生成向量计数")).toHaveTextContent("向量 3 / 10");
    expect(within(summary).getByLabelText("UCS 分类计数")).toHaveTextContent("UCS 2 / 10");
    expect(summary).toHaveTextContent("等待刷新确认");
    expect(summary).toHaveTextContent("任务有失败");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "后台索引任务" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /暂停|重试|增量扫描/ })).not.toBeInTheDocument();
  });

  it("uses the compact button only for parent navigation, including keyboard activation", async () => {
    const onOpen = vi.fn();
    const initial = props();
    render(<IndexProgressPanel {...initial} presentation="summary" onOpen={onOpen} />);
    const action = screen.getByRole("button", { name: "后台索引进度" });
    expect(action).not.toHaveAttribute("aria-expanded");
    expect(action).not.toHaveAttribute("aria-controls");
    expect(action).not.toHaveAttribute("aria-haspopup");
    const user = userEvent.setup();
    action.focus();
    await user.keyboard("{Enter}");
    expect(onOpen).toHaveBeenCalledTimes(1);
    expect(action).toHaveFocus();
    await user.click(action);
    expect(onOpen).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(initial.onControl).not.toHaveBeenCalled();
    expect(initial.onScan).not.toHaveBeenCalled();
    expect(initial.onRefresh).not.toHaveBeenCalled();
  });

  it("allows omitted navigation without opening anything", () => {
    render(<IndexProgressPanel {...props()} presentation={undefined} />);
    fireEvent.click(screen.getByRole("button", { name: "后台索引进度" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "后台索引任务" })).not.toBeInTheDocument();
  });

  it.each([false, undefined])("keeps pending planning totals unknown with indexPlanReady=%s", (ready) => {
    const entry = job();
    entry.progress!.indexPlanReady = ready;
    entry.progress!.discoveryComplete = ready === false;
    entry.progress!.metadata.total = null;
    entry.progress!.vectors.total = 0;
    entry.progress!.ucs.total = 0;
    const view = render(<IndexProgressPanel {...props([entry])} presentation="summary" />);
    expect(screen.getByLabelText("提取文件信息计数")).toHaveTextContent("提取 6 / 待确认");
    expect(screen.getByLabelText("生成向量计数")).toHaveTextContent("向量 3 / 待确认");
    expect(screen.getByLabelText("UCS 分类计数")).toHaveTextContent("UCS 2 / 待确认");
    const planned = structuredClone(entry);
    planned.progress!.indexPlanReady = true;
    planned.progress!.metadata.total = 0;
    planned.progress!.metadata.processed = 0;
    planned.progress!.vectors.processed = 0;
    planned.progress!.ucs.processed = 0;
    view.rerender(<IndexProgressPanel {...props([planned])} presentation="summary" />);
    expect(screen.getByLabelText("提取文件信息计数")).toHaveTextContent("提取 0 / 0（无需处理）");
    expect(screen.getByLabelText("生成向量计数")).toHaveTextContent("向量 0 / 0（无需处理）");
    expect(screen.getByLabelText("UCS 分类计数")).toHaveTextContent("UCS 0 / 0（无需处理）");
    expect(screen.getByLabelText("索引进度摘要")).not.toHaveTextContent("100%");
  });

  it.each(["legacy", "empty"])("does not fabricate zero stage counts for %s jobs", (kind) => {
    const legacy = job("completed");
    delete legacy.progress;
    render(<IndexProgressPanel {...props(kind === "legacy" ? [legacy] : [])} presentation="summary" />);
    for (const label of ["提取文件信息计数", "生成向量计数", "UCS 分类计数"]) {
      if (kind === "legacy") expect(screen.getByLabelText(label)).toHaveTextContent("未知 / 待确认");
      else expect(screen.queryByLabelText(label)).not.toBeInTheDocument();
    }
    expect(screen.getByLabelText("索引进度摘要")).not.toHaveTextContent("0 / 0");
    expect(screen.getByLabelText("索引进度摘要")).not.toHaveTextContent("100%");
  });

  it.each(["waiting", "refreshing", "ready", "failed"] as const)("keeps counters and the %s refresh indicator visible with active jobs", (state) => {
    render(<IndexProgressPanel {...props()} presentation="summary" refresh={{ state, jobIds: ["scan"] }} />);
    const labels = { waiting: "等待刷新素材库 / UCS 分类", refreshing: "正在刷新素材库 / UCS 分类", ready: "UCS 分类已更新", failed: "刷新失败，已写入数据保留" };
    expect(screen.getByLabelText("索引进度摘要")).toHaveTextContent(labels[state]);
    expect(screen.getByLabelText("提取文件信息计数")).toHaveTextContent("6 / 10");
    expect(screen.getByLabelText("生成向量计数")).toHaveTextContent("3 / 10");
    expect(screen.getByLabelText("UCS 分类计数")).toHaveTextContent("2 / 10");
    if (state === "failed") expect(screen.getByRole("alert")).toHaveTextContent(labels[state]);
  });

  it("shows status and refresh errors without replacing the last reported counters", () => {
    render(<IndexProgressPanel {...props()} presentation="summary" statusError="jobs offline" refresh={{ state: "failed", jobIds: ["scan"], error: "facets offline" }} />);
    const summary = screen.getByRole("alert");
    expect(summary).toHaveTextContent("jobs offline");
    expect(summary).toHaveTextContent("facets offline");
    expect(summary).toHaveTextContent("Metal · 提取文件信息");
    expect(screen.getByLabelText("提取文件信息计数")).toHaveTextContent("6 / 10");
    expect(screen.getByLabelText("生成向量计数")).toHaveTextContent("3 / 10");
    expect(screen.getByLabelText("UCS 分类计数")).toHaveTextContent("2 / 10");
  });

  it("keeps current counters and reports failures outside the focused job", () => {
    const current = job();
    current.progress!.metadata.failed = 0;
    current.progress!.vectors.failed = 0;
    current.progress!.recentErrors = [];
    const failed = { ...job("failed"), id: "older", library_name: "Older", error: "older failure" };
    render(<IndexProgressPanel {...props([current, failed])} presentation="summary" />);
    const summary = screen.getByLabelText("索引进度摘要");
    expect(summary).toHaveTextContent("Metal · 提取文件信息");
    expect(summary).toHaveTextContent("任务有失败");
    expect(screen.getByLabelText("提取文件信息计数")).toHaveTextContent("6 / 10");
  });

  it.each(["summary", "page"] as const)("does not start, control, refresh or navigate on mounting %s", (presentation) => {
    const initial = props();
    const onOpen = vi.fn();
    const view = render(<IndexProgressPanel {...initial} presentation={presentation} onOpen={onOpen} />);
    view.rerender(<IndexProgressPanel {...initial} presentation={presentation} jobs={structuredClone(initial.jobs)} onOpen={onOpen} />);
    expect(initial.onScan).not.toHaveBeenCalled();
    expect(initial.onControl).not.toHaveBeenCalled();
    expect(initial.onRefresh).not.toHaveBeenCalled();
    expect(onOpen).not.toHaveBeenCalled();
  });
});

describe("index management page", () => {
  it("shows the latest completed attempt instead of an older failed attempt", () => {
    const latest = { ...job("completed"), id: "latest", library_name: "Latest library" };
    const older = { ...job("failed"), id: "older", library_name: "Old library" };
    render(<IndexProgressPanel {...props([latest, older])} />);
    expect(screen.getByLabelText("索引进度摘要")).toHaveTextContent("Latest library");
    expect(screen.getByLabelText("索引进度摘要")).not.toHaveTextContent("Old library");
  });

  it("places incremental library actions before long job history", () => {
    render(<IndexProgressPanel {...props([job("completed")])} />);
    page();
    const libraries = screen.getByRole("region", { name: "补齐素材库信息" });
    const history = screen.getByRole("article", { name: "索引任务 Metal" });
    expect(libraries.compareDocumentPosition(history) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("collapses only older completed jobs while keeping the latest and every actionable job available", () => {
    const latest = { ...job("completed"), id: "latest", library_name: "Latest" };
    const actionable = ["indexing", "paused", "failed", "pausing", "cancelling"].map((state) => ({ ...job(state), id: state, library_name: state }));
    const older = Array.from({ length: 8 }, (_, index) => ({ ...job("completed"), id: `old-${index}`, library_name: `Old ${index}` }));
    render(<IndexProgressPanel {...props([latest, ...older, ...actionable])} />);
    page();
    const history = screen.getByRole("group", { name: "历史任务" });
    expect(history.tagName).toBe("DETAILS");
    expect(history).not.toHaveAttribute("open");
    expect(within(history).getByText("历史任务（8）").tagName).toBe("SUMMARY");
    const libraries = screen.getByRole("region", { name: "补齐素材库信息" });
    expect(libraries.compareDocumentPosition(history) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByLabelText("索引进度摘要")).toHaveTextContent("indexing · 提取文件信息");
    for (const entry of [latest, ...actionable]) {
      const article = screen.getByRole("article", { name: `索引任务 ${entry.library_name}` });
      expect(article).toBeVisible();
      expect(history).not.toContainElement(article);
    }
    for (const entry of older) {
      expect(within(history).getByLabelText(`索引任务 ${entry.library_name}`)).not.toBeVisible();
    }
    expect(screen.getByRole("button", { name: "暂停 indexing" })).toBeEnabled();
    for (const state of ["paused", "failed"]) {
      expect(screen.getByRole("button", { name: `继续 / 重试 ${state}` })).toBeEnabled();
    }
    fireEvent.click(within(history).getByText("历史任务（8）"));
    const partial = within(history).getByRole("article", { name: "索引任务 Old 0" });
    expect(partial).toBeVisible();
    expect(within(partial).getByText("已完成（部分失败）")).toBeVisible();
    expect(within(partial).getByText("fixture decoding failure")).toBeVisible();
    expect(within(partial).getByText("等待刷新确认")).toBeVisible();
  });

  it.each([0, 1])("omits empty history with %s completed jobs", (count) => {
    render(<IndexProgressPanel {...props(count ? [job("completed")] : [])} />);
    page();
    expect(screen.queryByRole("group", { name: "历史任务" })).not.toBeInTheDocument();
  });

  it("preserves history expansion and keyboard focus across polling and new completed jobs", async () => {
    const initial = props([
      { ...job("completed"), id: "latest", library_name: "Latest" },
      { ...job("completed"), id: "older", library_name: "Older" },
      { ...job("paused"), id: "paused", library_name: "Paused" },
    ]);
    const view = render(<IndexProgressPanel {...initial} />);
    page();
    const user = userEvent.setup();
    const history = screen.getByRole("group", { name: "历史任务" });
    const summary = within(history).getByText("历史任务（1）");
    const globalKey = vi.fn();
    window.addEventListener("keydown", globalKey);
    try {
      summary.focus();
      expect(summary).toHaveFocus();
      expect(fireEvent.keyDown(summary, { key: "Enter" })).toBe(true);
      fireEvent.click(summary);
      expect(history).toHaveAttribute("open");
      expect(summary).toHaveFocus();
      const polled = [
        { ...job("completed"), id: "newest", library_name: "Newest" },
        ...structuredClone(initial.jobs),
      ];
      view.rerender(<IndexProgressPanel {...initial} jobs={polled} refresh={{ state: "ready", jobIds: ["older"] }} />);
      expect(screen.getByRole("group", { name: "历史任务" })).toBe(history);
      expect(history).toHaveAttribute("open");
      expect(summary).toHaveTextContent("历史任务（2）");
      expect(summary).toHaveFocus();
      const older = within(history).getByRole("article", { name: "索引任务 Older" });
      expect(within(older).getByText("UCS 分类已更新")).toBeVisible();
      expect(within(history).getByRole("article", { name: "索引任务 Latest" })).toBeVisible();
      const retry = screen.getByRole("button", { name: "继续 / 重试 Paused" });
      retry.focus();
      view.rerender(<IndexProgressPanel {...initial} jobs={structuredClone(polled)} />);
      expect(retry).toHaveFocus();
      expect(history).toHaveAttribute("open");
      summary.focus();
      expect(fireEvent.keyDown(summary, { key: " ", code: "Space" })).toBe(true);
      fireEvent.click(summary);
      expect(history).not.toHaveAttribute("open");
      view.rerender(<IndexProgressPanel {...initial} jobs={structuredClone(polled)} />);
      expect(history).not.toHaveAttribute("open");
      expect(summary).toHaveFocus();
      expect(globalKey).not.toHaveBeenCalled();
      await user.keyboard("{Escape}");
      expect(summary).toHaveFocus();
      expect(page()).toBeVisible();
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    } finally { window.removeEventListener("keydown", globalKey); }
  });

  it("keeps an older job actionable when polling changes it from completed to failed", () => {
    const initial = props([
      { ...job("completed"), id: "latest", library_name: "Latest" },
      { ...job("completed"), id: "older", library_name: "Older" },
      { ...job("completed"), id: "oldest", library_name: "Oldest" },
    ]);
    const view = render(<IndexProgressPanel {...initial} />);
    page();
    const history = screen.getByRole("group", { name: "历史任务" });
    const summary = within(history).getByText("历史任务（2）");
    summary.focus();
    const polled = initial.jobs.map((entry) => entry.id === "older" ? { ...entry, state: "failed" } : entry);
    view.rerender(<IndexProgressPanel {...initial} jobs={polled} />);
    expect(summary).toHaveFocus();
    expect(summary).toHaveTextContent("历史任务（1）");
    expect(history).not.toHaveAttribute("open");
    const retry = screen.getByRole("button", { name: "继续 / 重试 Older" });
    expect(retry).toBeVisible();
    expect(history).not.toContainElement(retry);
  });

  it("keeps the management page in normal flow with its own scrolling and a compact footer", () => {
    render(<IndexProgressPanel {...props()} />);
    expect(page()).toBeVisible();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "关闭索引进度" })).not.toBeInTheDocument();
    const pageRule = progressCss.match(/\.index-progress--page\s*\{([^}]+)\}/)?.[1] ?? "";
    expect(pageRule).toMatch(/height:\s*100%/);
    expect(pageRule).toMatch(/min-height:\s*0/);
    expect(pageRule).toMatch(/overflow:\s*auto/);
    expect(progressCss).not.toMatch(/position:\s*(absolute|fixed)/);
    expect(progressCss).not.toContain("aria-expanded");
    expect(progressCss).toMatch(/\.index-progress__summary\s*\{[^}]*flex-wrap:\s*wrap/);
    expect(progressCss).toMatch(/\.index-progress__stage-count\s*\{[^}]*white-space:\s*nowrap/);
    expect(progressCss).toMatch(/\.index-status-footer\s*\{[^}]*grid-row:\s*5/);
    expect(progressCss).toMatch(/\.index-status-footer\s*\{[^}]*padding:\s*3px 8px/);
    expect(progressCss).toMatch(/\.index-status-footer\s*\{[^}]*border-top:\s*1px solid/);
    expect(progressCss).toMatch(/\.index-progress__open\s*\{[^}]*min-height:\s*24px/);
  });

  it("separates extraction, empty tags, unsupported formats, failures and reused committed work", () => {
    render(<IndexProgressPanel {...props()} />);
    const panel = page();
    expect(within(panel).getByText("提取 2 · 无内嵌信息 1 · 不支持提取 1 · 失败 1 · 复用 1")).toBeVisible();
    expect(within(panel).getByText("含描述 2 · 含关键词 1")).toBeVisible();
    expect(within(panel).getByRole("progressbar", { name: "提取文件信息进度 Metal" })).toHaveAttribute("value", "6");
    expect(within(panel).getByRole("progressbar", { name: "生成向量进度 Metal" })).toHaveAttribute("value", "3");
    expect(within(panel).getByText("写入 1 · 复用 1 · 失败 1")).toBeVisible();
    expect(within(panel).getByText("fixture decoding failure")).toBeVisible();
    expect(within(panel).getByTitle("E:\\fixtures\\bad.wav")).toHaveTextContent("bad.wav");
  });

  it("keeps unknown discovery totals indeterminate and known zero totals empty rather than 100 percent", () => {
    const entry = job();
    entry.progress!.stage = "discover";
    entry.progress!.discoveryComplete = false;
    entry.progress!.metadata.total = null;
    entry.progress!.indexPlanReady = true;
    entry.progress!.vectors.total = 0;
    render(<IndexProgressPanel {...props([entry])} />);
    const panel = page();
    expect(within(panel).getByRole("progressbar", { name: "发现文件进度 Metal" })).not.toHaveAttribute("value");
    expect(within(panel).queryByRole("progressbar", { name: "提取文件信息进度 Metal" })).not.toBeInTheDocument();
    expect(within(panel).getByText("已处理 6 · 总量待确认")).toBeVisible();
    expect(within(panel).queryByRole("progressbar", { name: "生成向量进度 Metal" })).not.toBeInTheDocument();
    expect(within(panel).getByText("无需处理（0 个）")).toBeVisible();
    expect(panel).not.toHaveTextContent("100%");
  });

  it.each([false, undefined])("keeps unplanned vector and UCS zero totals unknown with indexPlanReady=%s", (ready) => {
    const entry = job();
    entry.progress!.indexPlanReady = ready;
    entry.progress!.discoveryComplete = ready === false;
    entry.progress!.vectors.total = 0;
    entry.progress!.ucs.total = 0;
    render(<IndexProgressPanel {...props([entry])} />);
    const panel = page();
    expect(within(panel).queryByRole("progressbar", { name: "生成向量进度 Metal" })).not.toBeInTheDocument();
    expect(within(panel).queryByRole("progressbar", { name: "UCS 分类进度 Metal" })).not.toBeInTheDocument();
    expect(within(panel).getByText("已处理 3 · 总量待确认")).toBeVisible();
    expect(within(panel).getByText("已处理 2 · 总量待确认")).toBeVisible();
    expect(within(panel).queryByText("无需处理（0 个）")).not.toBeInTheDocument();
  });

  it.each(["paused", "failed", "completed", "pausing", "cancelling"])("does not claim discovery is running or animate unknown stages for a %s job", (state) => {
    const entry = job(state);
    entry.progress!.stage = "discover";
    entry.progress!.discoveryComplete = false;
    entry.progress!.indexPlanReady = false;
    entry.progress!.metadata.total = null;
    entry.progress!.vectors.total = 0;
    entry.progress!.ucs.total = 0;
    render(<IndexProgressPanel {...props([entry])} />);
    const panel = page();
    expect(within(panel).queryByText(/正在发现/)).not.toBeInTheDocument();
    expect(within(panel).getByText("发现未完成 · 10 个")).toBeVisible();
    expect(within(panel).queryByRole("progressbar")).not.toBeInTheDocument();
    expect(within(panel).getByText("已处理 6 · 总量待确认")).toBeVisible();
    expect(within(panel).getByText("已处理 3 · 总量待确认")).toBeVisible();
    expect(within(panel).getByText("已处理 2 · 总量待确认")).toBeVisible();
    expect(panel.querySelector('[aria-current="step"]')).toBeNull();
    expect(panel).not.toHaveTextContent("无需处理（0 个）");
    expect(panel).not.toHaveTextContent("100%");
    if (state === "completed") {
      expect(within(panel).getByText("已完成（部分失败）")).toBeVisible();
      expect(within(panel).getByText("fixture decoding failure")).toBeVisible();
    }
  });

  it.each(["metadata", "vectors", "ucs", "models", "saving"] as const)("animates only the active %s stage when pending totals are unknown", (stage) => {
    const entry = job();
    entry.progress!.stage = stage;
    entry.progress!.metadata.total = null;
    entry.progress!.indexPlanReady = false;
    const labels = { metadata: "提取文件信息", vectors: "生成向量", ucs: "UCS 分类", models: "准备模型", saving: "保存索引" };
    render(<IndexProgressPanel {...props([entry])} />);
    const panel = page();
    const active = within(panel).getByRole("progressbar", { name: `${labels[stage]}进度 Metal` });
    expect(active).not.toHaveAttribute("value");
    expect(active.closest("li")).toHaveAttribute("aria-current", "step");
    expect(within(panel).getAllByRole("progressbar")).toEqual([active]);
  });

  it("does not infer discovery activity from an incomplete flag during another stage", () => {
    const entry = job();
    entry.progress!.discoveryComplete = false;
    render(<IndexProgressPanel {...props([entry])} />);
    const panel = page();
    expect(within(panel).getByText("发现未完成 · 10 个")).toBeVisible();
    expect(within(panel).queryByRole("progressbar", { name: "发现文件进度 Metal" })).not.toBeInTheDocument();
  });

  it.each(["paused", "failed", "completed"])("preserves known partial stage counts for a %s job", (state) => {
    render(<IndexProgressPanel {...props([job(state)])} />);
    const panel = page();
    expect(within(panel).getByText("发现完成 · 10 个")).toBeVisible();
    expect(within(panel).getByRole("progressbar", { name: "提取文件信息进度 Metal" })).toHaveAttribute("value", "6");
    expect(within(panel).getByRole("progressbar", { name: "生成向量进度 Metal" })).toHaveAttribute("value", "3");
    expect(within(panel).getByRole("progressbar", { name: "UCS 分类进度 Metal" })).toHaveAttribute("value", "2");
    for (const bar of within(panel).getAllByRole("progressbar")) expect(bar).toHaveAttribute("max", "10");
    expect(within(panel).getByText("写入 1 · 复用 1 · 失败 1")).toBeVisible();
  });

  it("falls back to completed discovery for legacy planning and explains source tag counts", () => {
    const entry = job();
    entry.progress!.vectors.total = 0;
    render(<IndexProgressPanel {...props([entry])} />);
    const panel = page();
    expect(within(panel).getByText("无需处理（0 个）")).toBeVisible();
    expect(within(panel).getByText("含描述 2 · 含关键词 1")).toHaveAttribute("title", "源标签读取，不覆盖个人值");
  });

  it("labels legacy progress as unknown rather than converting legacy completed counters to stage totals", () => {
    const entry = job("completed");
    delete entry.progress;
    render(<IndexProgressPanel {...props([entry])} />);
    const panel = page();
    expect(within(panel).getByText(/旧任务未提供分阶段进度/)).toBeVisible();
    expect(within(panel).queryByRole("progressbar")).not.toBeInTheDocument();
    expect(screen.getByLabelText("索引进度摘要")).toHaveTextContent("等待刷新确认");
  });

  it.each(["discover", "metadata", "models", "vectors", "ucs", "saving"] as const)("shows the backend %s stage without guessing whole-job percentages", (stage) => {
    const entry = job();
    entry.progress!.stage = stage;
    const labels = { discover: "发现文件", metadata: "提取文件信息", models: "准备模型", vectors: "生成向量", ucs: "UCS 分类", saving: "保存索引" };
    render(<IndexProgressPanel {...props([entry])} />);
    expect(screen.getByLabelText("索引进度摘要")).toHaveTextContent(labels[stage]);
    expect(screen.getByLabelText("索引进度摘要")).not.toHaveTextContent("100%");
  });

  it("reports frontend completion only after refresh ready includes that job", () => {
    const initial = props([job("completed")]);
    initial.jobs[0].progress!.metadata.failed = 0;
    initial.jobs[0].progress!.vectors.failed = 0;
    initial.jobs[0].progress!.recentErrors = [];
    const view = render(<IndexProgressPanel {...initial} refresh={{ state: "refreshing", jobIds: ["scan"] }} />);
    expect(screen.getByLabelText("索引进度摘要")).toHaveTextContent("正在刷新素材库 / UCS 分类");
    view.rerender(<IndexProgressPanel {...initial} refresh={{ state: "ready", jobIds: [] }} />);
    expect(screen.getByLabelText("索引进度摘要")).toHaveTextContent("等待刷新确认");
    view.rerender(<IndexProgressPanel {...initial} refresh={{ state: "ready", jobIds: ["scan"] }} />);
    expect(screen.getByLabelText("索引进度摘要")).toHaveTextContent("已完成 · UCS 分类已更新");
  });

  it("labels completed partial failures without classifying empty or unsupported extraction as failure", () => {
    const entry = job("completed");
    const initial = props([entry]);
    const view = render(<IndexProgressPanel {...initial} refresh={{ state: "ready", jobIds: ["scan"] }} />);
    expect(screen.getByLabelText("索引进度摘要")).toHaveTextContent("已完成（部分失败）");
    expect(screen.getByLabelText("索引进度摘要")).not.toHaveTextContent("全成功");
    const clean = structuredClone(entry);
    clean.progress!.metadata.failed = 0;
    clean.progress!.vectors.failed = 0;
    clean.progress!.recentErrors = [];
    view.rerender(<IndexProgressPanel {...initial} jobs={[clean]} refresh={{ state: "ready", jobIds: ["scan"] }} />);
    expect(screen.getByLabelText("索引进度摘要")).toHaveTextContent("已完成 · UCS 分类已更新");
    expect(screen.getByLabelText("索引进度摘要")).not.toHaveTextContent("部分失败");
  });

  it("prefers the current progress path to the legacy path", () => {
    const entry = job();
    entry.progress!.currentPath = "E:\\fixtures\\live.wav";
    render(<IndexProgressPanel {...props([entry])} />);
    page();
    expect(screen.getByTitle("E:\\fixtures\\live.wav")).toHaveTextContent("live.wav");
    expect(screen.queryByTitle(entry.current_path)).not.toBeInTheDocument();
  });

  it("keeps page controls focused on Escape without triggering player hotkeys", async () => {
    render(<IndexProgressPanel {...props([job("paused")])} />);
    const user = userEvent.setup();
    const globalKey = vi.fn();
    window.addEventListener("keydown", globalKey);
    try {
      const action = screen.getByRole("button", { name: "继续 / 重试 Metal" });
      action.focus();
      fireEvent.keyDown(action, { key: " ", code: "Space" });
      fireEvent.keyDown(action, { key: "ArrowRight" });
      await user.keyboard("{Escape}");
      expect(action).toHaveFocus();
      expect(page()).toBeVisible();
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      expect(globalKey).not.toHaveBeenCalled();
    } finally { window.removeEventListener("keydown", globalKey); }
  });

  it("does not take focus on mount or dismiss the page on outside clicks", async () => {
    const outside = document.createElement("button");
    document.body.append(outside);
    outside.focus();
    try {
      render(<IndexProgressPanel {...props()} />);
      expect(outside).toHaveFocus();
      const user = userEvent.setup();
      screen.getByRole("button", { name: "暂停 Metal" }).focus();
      await user.click(outside);
      expect(page()).toBeVisible();
      expect(outside).toHaveFocus();
    } finally { outside.remove(); }
  });

  it("retains focus and shows all jobs when polling updates counters", () => {
    const initial = props(Array.from({ length: 7 }, (_, index) => ({ ...job("paused"), id: `job-${index}` })));
    const view = render(<IndexProgressPanel {...initial} />);
    page();
    const action = screen.getAllByRole("button", { name: /继续 \/ 重试/ })[5];
    action.focus();
    view.rerender(<IndexProgressPanel {...initial} jobs={initial.jobs.map((entry) => ({ ...entry, completed: 5 }))} />);
    expect(action).toHaveFocus();
    expect(screen.getAllByRole("button", { name: /继续 \/ 重试/ })).toHaveLength(7);
  });

  it.each(["paused", "failed"])("allows %s retry with local errors and synchronous duplicate prevention", async (state) => {
    const initial = props([job(state)]);
    const pending = deferred();
    initial.onControl.mockReturnValueOnce(pending.promise);
    render(<IndexProgressPanel {...initial} />);
    page();
    const action = screen.getByRole("button", { name: "继续 / 重试 Metal" });
    fireEvent.click(action);
    fireEvent.click(action);
    expect(initial.onControl).toHaveBeenCalledExactlyOnceWith("scan", "resume");
    expect(action).toBeDisabled();
    await act(async () => pending.reject(new Error("retry denied")));
    expect(screen.getByRole("alert")).toHaveTextContent("retry denied");
    expect(action).toBeEnabled();
    fireEvent.click(action);
    await flush();
    expect(initial.onControl).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("pauses active work, prevents another scan of that library, and disables transitional controls", async () => {
    const initial = props();
    const view = render(<IndexProgressPanel {...initial} />);
    page();
    expect(screen.getByRole("button", { name: "补齐信息 / 增量扫描 Metal" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "暂停 Metal" }));
    await flush();
    expect(initial.onControl).toHaveBeenCalledWith("scan", "pause");
    view.rerender(<IndexProgressPanel {...initial} jobs={[job("pausing")]} />);
    expect(screen.getByText("完成当前素材后暂停")).toBeVisible();
    expect(screen.queryByRole("button", { name: "暂停 Metal" })).not.toBeInTheDocument();
  });

  it("exposes per-library incremental scan only on request and handles busy and failure locally", async () => {
    const initial = props([]);
    const pending = deferred();
    initial.onScan.mockReturnValueOnce(pending.promise);
    render(<IndexProgressPanel {...initial} />);
    page();
    expect(initial.onScan).not.toHaveBeenCalled();
    const action = screen.getByRole("button", { name: "补齐信息 / 增量扫描 Metal" });
    fireEvent.click(action);
    fireEvent.click(action);
    expect(initial.onScan).toHaveBeenCalledExactlyOnceWith(library);
    expect(action).toBeDisabled();
    await act(async () => pending.reject(new Error("scan denied")));
    expect(action).toBeEnabled();
    expect(screen.getByRole("alert")).toHaveTextContent("scan denied");
  });

  it("shows refresh failure on the page and provides a busy-guarded retry without rescanning", async () => {
    const initial = props([job("completed")]);
    const pending = deferred();
    initial.onRefresh.mockReturnValueOnce(pending.promise);
    render(<IndexProgressPanel {...initial} refresh={{ state: "failed", jobIds: ["scan"], error: "facets offline" }} />);
    expect(screen.getByRole("alert")).toHaveTextContent("facets offline");
    page();
    const retry = screen.getByRole("button", { name: "重试刷新状态" });
    fireEvent.click(retry);
    fireEvent.click(retry);
    expect(initial.onRefresh).toHaveBeenCalledTimes(1);
    expect(initial.onScan).not.toHaveBeenCalled();
    expect(retry).toBeDisabled();
    await act(async () => pending.resolve());
  });

  it("drops obsolete action errors on ownership replacement", async () => {
    const initial = props([job("paused")]);
    const pending = deferred();
    initial.onControl.mockReturnValueOnce(pending.promise);
    const view = render(<IndexProgressPanel {...initial} owner={{}} />);
    page();
    fireEvent.click(screen.getByRole("button", { name: "继续 / 重试 Metal" }));
    view.rerender(<IndexProgressPanel {...initial} owner={{}} />);
    await act(async () => pending.reject(new Error("obsolete control failure")));
    expect(screen.queryByText(/obsolete control failure/)).not.toBeInTheDocument();
  });

  it("keeps same-library aliases busy while allowing independent incremental scans", async () => {
    const initial = props([]);
    const first = deferred();
    const second = deferred();
    const alias = { ...library, id: "alias", name: "Alias", rootPath: "e:/fixtures/metal/" };
    const other = { ...library, id: "other", name: "Other", rootPath: "E:\\fixtures\\other" };
    initial.onScan.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);
    render(<IndexProgressPanel {...initial} libraries={[library, alias, other]} />);
    const action = screen.getByRole("button", { name: "补齐信息 / 增量扫描 Metal" });
    const aliasAction = screen.getByRole("button", { name: "补齐信息 / 增量扫描 Alias" });
    const otherAction = screen.getByRole("button", { name: "补齐信息 / 增量扫描 Other" });
    fireEvent.click(action);
    expect(action).toBeDisabled();
    expect(aliasAction).toBeDisabled();
    fireEvent.click(aliasAction);
    expect(otherAction).toBeEnabled();
    fireEvent.click(otherAction);
    expect(initial.onScan).toHaveBeenCalledTimes(2);
    expect(initial.onScan).toHaveBeenNthCalledWith(1, library);
    expect(initial.onScan).toHaveBeenNthCalledWith(2, other);
    await act(async () => first.resolve());
    expect(action).toBeEnabled();
    expect(aliasAction).toBeEnabled();
    expect(otherAction).toBeDisabled();
    await act(async () => second.resolve());
    expect(otherAction).toBeEnabled();
  });

  it("keeps scans disabled while a same-library retry is pending through polling", async () => {
    const initial = props([job("paused")]);
    const pending = deferred();
    initial.onControl.mockReturnValueOnce(pending.promise);
    const view = render(<IndexProgressPanel {...initial} />);
    const scan = screen.getByRole("button", { name: "补齐信息 / 增量扫描 Metal" });
    expect(scan).toBeEnabled();
    fireEvent.click(screen.getByRole("button", { name: "继续 / 重试 Metal" }));
    view.rerender(<IndexProgressPanel {...initial} jobs={structuredClone(initial.jobs)} />);
    expect(scan).toBeDisabled();
    fireEvent.click(scan);
    expect(initial.onScan).not.toHaveBeenCalled();
    await act(async () => pending.resolve());
    expect(scan).toBeEnabled();
  });

  it("does not let an obsolete completion clear the replacement owner's busy state or errors", async () => {
    const initial = props([job("paused")]);
    const obsolete = deferred();
    const current = deferred();
    const owner = {};
    initial.onControl.mockReturnValueOnce(obsolete.promise).mockReturnValueOnce(current.promise);
    const view = render(<IndexProgressPanel {...initial} owner={{}} />);
    fireEvent.click(screen.getByRole("button", { name: "继续 / 重试 Metal" }));
    view.rerender(<IndexProgressPanel {...initial} owner={owner} />);
    const action = screen.getByRole("button", { name: "继续 / 重试 Metal" });
    expect(action).toBeEnabled();
    fireEvent.click(action);
    await act(async () => obsolete.reject(new Error("obsolete failure")));
    expect(action).toBeDisabled();
    expect(screen.queryByText(/obsolete failure/)).not.toBeInTheDocument();
    fireEvent.click(action);
    expect(initial.onControl).toHaveBeenCalledTimes(2);
    await act(async () => current.reject(new Error("current failure")));
    expect(action).toBeEnabled();
    expect(screen.getByRole("alert")).toHaveTextContent("current failure");
    view.rerender(<IndexProgressPanel {...initial} owner={{}} />);
    expect(screen.queryByText(/current failure/)).not.toBeInTheDocument();
  });

  it("retains pending action guards and exposes failures when switching presentations", async () => {
    const initial = props([job("paused")]);
    const pending = deferred();
    const owner = {};
    initial.onControl.mockReturnValueOnce(pending.promise);
    const view = render(<IndexProgressPanel {...initial} owner={owner} />);
    fireEvent.click(screen.getByRole("button", { name: "继续 / 重试 Metal" }));
    view.rerender(<IndexProgressPanel {...initial} owner={owner} presentation="summary" />);
    expect(screen.queryByRole("button", { name: "继续 / 重试 Metal" })).not.toBeInTheDocument();
    view.rerender(<IndexProgressPanel {...initial} owner={owner} />);
    expect(screen.getByRole("button", { name: "继续 / 重试 Metal" })).toBeDisabled();
    view.rerender(<IndexProgressPanel {...initial} owner={owner} presentation="summary" />);
    await act(async () => pending.reject(new Error("control unavailable")));
    expect(screen.getByRole("alert")).toHaveTextContent("control unavailable");
    expect(screen.getByLabelText("提取文件信息计数")).toHaveTextContent("6 / 10");
    view.rerender(<IndexProgressPanel {...initial} owner={owner} />);
    expect(screen.getByRole("alert")).toHaveTextContent("control unavailable");
    expect(screen.getByRole("button", { name: "继续 / 重试 Metal" })).toBeEnabled();
    expect(initial.onControl).toHaveBeenCalledTimes(1);
    expect(initial.onScan).not.toHaveBeenCalled();
    expect(initial.onRefresh).not.toHaveBeenCalled();
  });
});

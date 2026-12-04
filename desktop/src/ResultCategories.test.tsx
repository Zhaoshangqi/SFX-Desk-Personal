import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import ResultCategories from "./ResultCategories";

it("shows a capped category row and keeps the remaining exact category IDs reachable", async () => {
  const onCategory = vi.fn();
  const categories = Array.from({ length: 8 }, (_, index) => ({
    category: `fixture-${index + 1}`, categoryZh: `分类 ${index + 1}`, count: 1,
  }));
  const api = { request: vi.fn(async () => ({ total: 8, categories, uncategorized: 0 })) } as unknown as DesktopApi;
  render(<ResultCategories api={api} sessionId="focus" total={8} language="zh" pending={false} onCategory={onCategory} />);
  const more = await screen.findByRole("button", { name: "更多分类" });
  expect(screen.queryByRole("button", { name: "筛选分类 8 1条" })).not.toBeInTheDocument();
  fireEvent.click(more);
  fireEvent.click(screen.getByRole("button", { name: "筛选分类 8 1条" }));
  expect(onCategory).toHaveBeenCalledWith("fixture-8");
  fireEvent.click(screen.getByRole("button", { name: "收起分类" }));
  expect(screen.queryByRole("button", { name: "筛选分类 8 1条" })).not.toBeInTheDocument();
});
import type { DesktopApi } from "./lib/backend";

const counts = { total: 1189, categories: [{ category: "FIRE", categoryZh: "火", count: 584 }, { category: "MAGIC", categoryZh: "魔法", count: 123 }], uncategorized: 482 };

it("uses complete snapshot counts, never the loaded page, and exposes category selection", async () => {
  const request = vi.fn().mockResolvedValue(counts);
  const select = vi.fn();
  render(<ResultCategories api={{ request } as unknown as DesktopApi} sessionId="whole-result" total={1189} language="zh" pending={false} onCategory={select} />);
  fireEvent.click(await screen.findByRole("button", { name: "筛选火 584条" }));
  expect(request).toHaveBeenCalledWith("search_result_facets", { session_id: "whole-result" });
  expect(select).toHaveBeenCalledWith("FIRE");
  expect(screen.getByText(/1,189 条/)).toHaveClass("workbench-visually-hidden");
  expect(screen.getByRole("button", { name: "筛选未分类 482条" })).toBeVisible();
});

it("ignores late facets from a superseded search and retries failures explicitly", async () => {
  let finish: (value: unknown) => void = () => {};
  const request = vi.fn().mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; })).mockRejectedValueOnce(new Error("snapshot expired")).mockResolvedValueOnce({ ...counts, total: 3, categories: [{ category: "AIR", categoryZh: "气体", count: 3 }], uncategorized: 0 });
  const props = { api: { request } as unknown as DesktopApi, total: 3, language: "zh" as const, pending: false, onCategory: vi.fn() };
  const view = render(<ResultCategories {...props} sessionId="old" />);
  await waitFor(() => expect(request).toHaveBeenCalledTimes(1));
  view.rerender(<ResultCategories {...props} sessionId="new" />);
  await screen.findByText(/snapshot expired/);
  await act(async () => { finish(counts); });
  expect(screen.queryByRole("button", { name: "筛选火 584条" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "重试结果分类" }));
  expect(await screen.findByRole("button", { name: "筛选气体 3条" })).toBeVisible();
});

it("does not present mismatched totals as correct, or rerun inference to recover", async () => {
  const request = vi.fn().mockResolvedValue(counts);
  render(<ResultCategories api={{ request } as unknown as DesktopApi} sessionId="result" total={9} language="en" pending={false} onCategory={vi.fn()} />);
  expect(await screen.findByText(/分类统计与当前结果不一致/)).toBeVisible();
  expect(request).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole("button", { name: /筛选FIRE/ })).toBeNull();
});

it("uses the durable snapshot instead of an expiring session", async () => {
  const request = vi.fn().mockResolvedValue(counts);
  render(<ResultCategories api={{ request } as unknown as DesktopApi} sessionId="expired" treeNodeId="saved" total={1189} language="zh" pending={false} onCategory={vi.fn()} />);
  await screen.findByRole("button", { name: "筛选火 584条" });
  expect(request).toHaveBeenCalledWith("search_result_facets", { tree_node_id: "saved" });
});

it("refreshes classifications after indexing without searching again", async () => {
  const request = vi.fn().mockResolvedValueOnce(counts).mockResolvedValueOnce({ total: 1189, categories: [{ category: "AIR", categoryZh: "气体", count: 1189 }], uncategorized: 0 });
  const props = { api: { request } as unknown as DesktopApi, sessionId: "same-result", total: 1189, language: "zh" as const, pending: false, onCategory: vi.fn() };
  const view = render(<ResultCategories {...props} revision={0} />);
  await screen.findByRole("button", { name: "筛选火 584条" });
  view.rerender(<ResultCategories {...props} revision={1} />);
  expect(screen.queryByRole("button", { name: "筛选火 584条" })).toBeNull();
  await screen.findByRole("button", { name: "筛选气体 1189条" });
  expect(request.mock.calls.map(([method]) => method)).toEqual(["search_result_facets", "search_result_facets"]);
});

it("does not show perpetual loading for an unsupported legacy response", async () => {
  const request = vi.fn().mockResolvedValue(null);
  render(<ResultCategories api={{ request } as unknown as DesktopApi} sessionId="result" total={9} language="en" pending={false} onCategory={vi.fn()} />);
  await waitFor(() => expect(request).toHaveBeenCalledTimes(1));
  await waitFor(() => expect(screen.queryByRole("region", { name: "结果分类标签" })).toBeNull());
});

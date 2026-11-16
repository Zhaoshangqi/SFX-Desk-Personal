import { render, screen, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import ProgressiveSearchPreview from "./ProgressiveSearchPreview";
import type { SearchProgress } from "./progressive-search";

const progress: SearchProgress = { version: 1, state: "provisional", revision: 1, stage: "ann", approximate: true, total: null, results: [{ id: 2, libraryId: "fixture", path: "E:\\door.wav", fileName: "door.wav", parentPath: "E:\\", extension: "wav", sizeBytes: 10, score: null, durationMs: 1250, ucsCatid: "DOOR" }] };

it("renders compact read-only name/category/duration columns and an unknown total", () => {
  render(<ProgressiveSearchPreview progress={progress} onCancel={vi.fn()} />);
  const table = screen.getByRole("table", { name: "临时候选素材" });
  expect(within(table).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual(["名称", "分类", "时长"]);
  expect(within(table).getByRole("cell", { name: "door.wav" })).toBeVisible();
  expect(within(table).getByRole("cell", { name: "DOOR" })).toBeVisible();
  expect(within(table).getByRole("cell", { name: "1.25 s" })).toBeVisible();
  expect(screen.getByText(/总数未知/)).toBeVisible();
  expect(screen.getByText("临时近似预览 · 只读")).toBeVisible();
  expect(within(table).queryByRole("button")).not.toBeInTheDocument();
});

it("distinguishes ranked finalizing rows from approximate candidates without claiming completion", () => {
  render(<ProgressiveSearchPreview progress={{ ...progress, stage: "finalizing", approximate: false }} onCancel={vi.fn()} />);
  expect(screen.getByRole("status")).toHaveTextContent("排序已完成，正在保存完整结果");
  expect(screen.getByRole("status")).not.toHaveTextContent("重新排序");
  expect(screen.getByText(/总数未知/)).toBeVisible();
  expect(screen.getByText(/只读/)).toBeVisible();
});

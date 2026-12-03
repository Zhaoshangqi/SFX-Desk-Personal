import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import LibraryHealth from "./LibraryHealth";
import type { LibraryHealthReport } from "./LibraryHealth";
import type { DesktopApi } from "./lib/backend";

const libraries = [{ id: "a", name: "Foley" }, { id: "b", name: "Design" }];

function report(overrides: Partial<LibraryHealthReport> = {}): LibraryHealthReport {
  return {
    library_id: "a", after_id: 0, next_after_id: 7,
    root: { path: "Z:/Foley", status: "offline" },
    counts: { original: 0, remapped: 0, missing: 0, inconclusive: 2 },
    probes: { used: 1, limited: false },
    rows: [6, 7].map((file_id) => ({
      file_id, indexed_path: `Z:/Foley/${file_id}.wav`, resolved_path: null, proposed_path: null,
      status: "inconclusive", reason: "source_unconfirmed", size_bytes: 4096, duration_ms: 512,
    })),
    mapping: null,
    duplicates: {
      suspect_groups: [[6, 7]], exact_groups: [],
      hash: { requested: false, attempted: 0, verified: 0, eligible: 0, limited: false },
    },
    ...overrides,
  };
}

function apiFor(...responses: Array<LibraryHealthReport | Error>) {
  const request = vi.fn(async (_method: string, _params?: Record<string, unknown>) => {
    const response = responses.shift();
    if (response instanceof Error) throw response;
    return response;
  });
  const api: Pick<DesktopApi, "request"> = { request: request as DesktopApi["request"] };
  return { api, request };
}

describe("LibraryHealth", () => {
  it("checks only on request and separates an offline root from metadata suspects", async () => {
    const { api, request } = apiFor(report());
    render(<LibraryHealth api={api} libraries={libraries} />);
    expect(request).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "检查素材库" }));
    expect(await screen.findByText("根目录离线")).toBeVisible();
    expect(screen.getByText("疑似重复 · 1 组")).toBeVisible();
    expect(screen.getByText("精确重复 · 未验证")).toBeVisible();
    expect(request).toHaveBeenCalledWith("library_health", { library_id: "a", after_id: 0 });
  });

  it("requires a separate exact check and preserves the current page cursor", async () => {
    const hash = { requested: true, attempted: 2, verified: 2, eligible: 2, limited: false };
    const { api, request } = apiFor(report(), report({ after_id: 7, next_after_id: null }),
      report({ after_id: 7, next_after_id: null, duplicates: { suspect_groups: [], exact_groups: [[6, 7]], hash } }));
    render(<LibraryHealth api={api} libraries={libraries} />);
    fireEvent.click(screen.getByRole("button", { name: "检查素材库" }));
    fireEvent.click(await screen.findByRole("button", { name: "下一页" }));
    expect(await screen.findByText("第 2 页")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "验证本页精确重复" }));
    expect(await screen.findByText("精确重复 · 1 组")).toBeVisible();
    expect(request.mock.calls).toEqual([
      ["library_health", { library_id: "a", after_id: 0 }],
      ["library_health", { library_id: "a", after_id: 7 }],
      ["library_health", { library_id: "a", after_id: 7, verify_exact: true }],
    ]);
  });

  it("pages the submitted mapping rather than an edited draft and never saves it", async () => {
    const mapping = { original_root: "Z:/Foley", replacement_root: "E:/Foley", status: "reachable" as const };
    const proposalRows = report().rows.map((row) => ({ ...row, proposed_path: `E:/Foley/${row.file_id}.wav` }));
    const { api, request } = apiFor(report({ mapping, duplicates: null, rows: proposalRows }),
      report({ after_id: 7, next_after_id: null, mapping, duplicates: null }));
    render(<LibraryHealth api={api} libraries={libraries} />);
    const input = screen.getByRole("textbox", { name: "替代根目录" });
    fireEvent.change(input, { target: { value: "E:/Foley" } });
    fireEvent.click(screen.getByRole("button", { name: "预演映射" }));
    expect(await screen.findByText("映射预演（只读）")).toBeVisible();
    expect(screen.getByText("E:/Foley/6.wav")).toBeVisible();
    fireEvent.change(input, { target: { value: "E:/Edited" } });
    fireEvent.click(screen.getByRole("button", { name: "下一页" }));
    expect(await screen.findByText("第 2 页")).toBeVisible();
    expect(request.mock.calls).toEqual([
      ["preview_library_mapping", { library_id: "a", replacement_root: "E:/Foley", after_id: 0 }],
      ["preview_library_mapping", { library_id: "a", replacement_root: "E:/Foley", after_id: 7 }],
    ]);
    expect(screen.queryByRole("button", { name: "验证本页精确重复" })).not.toBeInTheDocument();
  });

  it("changes library scope without retaining the old report and shows request failures", async () => {
    const { api, request } = apiFor(report(), new Error("Synthetic worker failure"));
    render(<LibraryHealth api={api} libraries={libraries} />);
    fireEvent.click(screen.getByRole("button", { name: "检查素材库" }));
    await screen.findByText("根目录离线");
    fireEvent.change(screen.getByRole("combobox", { name: "素材库" }), { target: { value: "b" } });
    expect(screen.queryByText("根目录离线")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "检查素材库" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Synthetic worker failure");
    expect(request).toHaveBeenLastCalledWith("library_health", { library_id: "b", after_id: 0 });
  });

  it("displays partial evidence without making zero missing look like a clean bill", async () => {
    const { api } = apiFor(report({ probes: { used: 160, limited: true } }));
    render(<LibraryHealth api={api} libraries={libraries} />);
    fireEvent.click(screen.getByRole("button", { name: "检查素材库" }));
    const table = await screen.findByRole("table", { name: "本页素材路径" });
    expect(within(table).getAllByText("未能确认")).toHaveLength(2);
    expect(screen.getByText("本页检查未完成")).toBeVisible();
  });
});

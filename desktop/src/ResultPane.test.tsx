import { fireEvent, render, screen, within } from "@testing-library/react";
import type { ComponentProps } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import ResultPane from "./ResultPane";
import { createAppColumns } from "./app-result-columns";
import workbenchCss from "./styles/workbench.css?raw";
import type { DesktopApi } from "./lib/backend";

it("folds only on demand and auditions the chosen variant without changing the original order", async () => {
  const file = (id: number, fileName: string) => ({ id, fileName, libraryId: "lib", parentPath: "pack", path: "pack/" + fileName, extension: "wav", sizeBytes: 24, score: null, semanticScore: 1 - id / 100 });
  const ref = file(1, "Reference.wav"), near = file(2, "Burst Near.wav"), far = file(3, "Burst Far.wav"), crack = file(4, "Crack.wav");
  const raw = [near, far, crack];
  const variants = vi.fn(async (method: string, params: Record<string, unknown>) => {
    if (method !== "similarity_variants") return null;
    return params.group_id ? { offset: 0, sourceTotal: 3, total: 1, results: [{ file: far, variantCount: 1 }] } :
      { offset: 0, sourceTotal: 3, total: 2, results: [{ file: near, variantCount: 2 }, { file: crack, variantCount: 1 }] };
  });
  const props = setup({ results: raw, sort: "similarity-desc", searchReferenceId: 1, similarityReference: ref,
    searchInfo: { results: raw, total: 3, sessionId: "session", totalIsExact: true, elapsedMs: 1, hasMore: false, warning: null } },
    { api: {request: variants} as unknown as DesktopApi });
  const toggle = screen.getByRole("button", { name: "折叠同源变体" });
  expect(variants.mock.calls.filter(([method]) => method === "similarity_variants")).toHaveLength(0);
  fireEvent.click(toggle);
  const expand = await screen.findByRole("button", {name: "展开 Burst Near.wav 的 2 个版本"});
  expect(screen.getByRole("button", {name: "试听参考 Reference.wav"})).toBeVisible();
  expect(screen.queryByRole("button", {name: "选择 Burst Far.wav"})).toBeNull();
  fireEvent.click(expand);
  const child = await screen.findByRole("button", {name: "选择 Burst Far.wav"});
  fireEvent.click(child);
  expect(props.onSelect).toHaveBeenLastCalledWith(far);
  fireEvent.dragStart(child);
  expect(props.onTransfer).toHaveBeenLastCalledWith([far.id]);
  fireEvent.click(toggle);
  expect(screen.getAllByRole("button", {name:/^选择 /}).map(b => b.getAttribute("aria-label"))).toEqual(raw.map(f => "选择 " + f.fileName));
});

function setup(overrides: Partial<ComponentProps<typeof ResultPane>["view"]> = {}, extra: Partial<ComponentProps<typeof ResultPane>> = {}) {
  const column = createAppColumns().focused();
  const files = [1, 2, 3].map((id) => ({ id, libraryId: "library", fileName: `row-${id}.wav`, path: `E:\\row-${id}.wav`, parentPath: "E:\\", extension: "wav", sizeBytes: 12, score: .5 }));
  const props: ComponentProps<typeof ResultPane> = { name: "Main", focused: true, pinned: false, collapsed: false, view: { ...column.view, results: files }, runtime: column.runtime, hasLibraries: true, canCheck: true, canDrag: true, durable: false, onFocus: vi.fn(), onConfigure: vi.fn(), onClose: vi.fn(), onSelect: vi.fn(), onCheck: vi.fn(), onPage: vi.fn(), onScroll: vi.fn(), onTransfer: vi.fn() };
  props.view = { ...props.view, ...overrides };
  render(<ResultPane {...props} {...extra} />);
  return props;
}

it("keeps result controls and snapshot counts in a single header", () => {
  setup({ searchInfo: { sessionId: "fixture", results: [], total: 3, elapsedMs: 1, hasMore: false, totalIsExact: true, warning: null } });
  const toolbar = screen.getByRole("group", { name: "结果栏 Main" }).querySelector(".result-pane__toolbar");
  expect(toolbar).toContainElement(screen.getByText(/共 3 条/));
  expect(toolbar).toContainElement(screen.getByRole("button", { name: "固定结果栏 Main" }));
});

it("does not advertise unavailable SoundSeeker import in the empty state", () => {
  setup({ results: [] }, { hasLibraries: false, supportsSoundSeekerImport: false });
  expect(screen.getByLabelText("结果内容 Main")).toHaveTextContent("添加素材目录");
  expect(screen.getByLabelText("结果内容 Main")).not.toHaveTextContent("SoundSeeker");
});

it("prioritizes waveform, translated category and real semantic score without showing keyword score as similarity", () => {
  const file = { id: 1, libraryId: "qa", fileName: "water.wav", path: "E:\\qa\\water.wav", parentPath: "E:\\qa", extension: "wav", sizeBytes: 12, score: 52, semanticScore: .658, durationMs: 94200, sampleRate: 96000, channels: 2, ucsCatid: "WATRBubl", ucsCategory: "WATER", ucsSubcategory: "Bubbles" };
  const props = setup({ results: [file, { ...file, id: 2, fileName: "keyword.wav", semanticScore: undefined }] }, { categoryNames: new Map([["WATRBubl", "水 › 气泡"]]) });
  const row = screen.getByRole("button", { name: "选择 water.wav" });
  expect(within(row).getByText("水 › 气泡")).toBeVisible();
  expect(within(row).getByText("0.66")).toBeVisible();
  expect(within(row).getByText("1:34")).toBeVisible();
  expect(within(row).getByText("96k")).toBeVisible();
  expect(within(row).getByText("立体声")).toBeVisible();
  expect(row.querySelector(".result-waveform")).not.toBeNull();
  expect(screen.getByRole("button", { name: "选择 keyword.wav" }).querySelector(".result-match")).toHaveTextContent("—");
  expect(document.querySelector(".result-table__header")).toHaveTextContent("匹配封面名称时长采样率声道分类");
  fireEvent.click(row.querySelector(".result-waveform")!);
  expect(props.onSelect).toHaveBeenCalledWith(file);
});

it("retains category fallback and unknown audio metadata without inventing values", () => {
  setup();
  const row = screen.getByRole("button", { name: "选择 row-1.wav" });
  expect(within(row).getByText("未分类")).toBeVisible();
  expect(within(row).queryByText("0.50")).toBeNull();
});

describe("result row gesture intent", () => {
  beforeEach(() => { vi.stubGlobal("PointerEvent", MouseEvent); });
  afterEach(() => { vi.unstubAllGlobals(); });
  it.each([[4, 0], [0, 4], [3, 3]])("does not audition after a %s/%s pixel selection drag", (deltaX, deltaY) => {
    const props = setup();
    const row = screen.getByRole("button", { name: "选择 row-1.wav" });
    fireEvent.pointerDown(row, { button: 0, clientX: 20, clientY: 20 });
    fireEvent.pointerMove(row, { clientX: 20 + deltaX, clientY: 20 + deltaY });
    fireEvent.pointerUp(row);
    fireEvent.click(row);
    expect(props.onSelect).not.toHaveBeenCalled();
    expect(props.onTransfer).not.toHaveBeenCalled();
    fireEvent.pointerDown(row, { button: 0, clientX: 20, clientY: 20 });
    fireEvent.pointerUp(row);
    fireEvent.click(row);
    expect(props.onSelect).toHaveBeenCalledTimes(1);
  });
  it("adds the visible anchor range without activating its player", () => {
    const props = setup();
    fireEvent.click(screen.getByRole("button", { name: "选择 row-1.wav" }), { ctrlKey: true });
    fireEvent.click(screen.getByRole("button", { name: "选择 row-3.wav" }), { shiftKey: true });
    expect(props.onCheck).toHaveBeenLastCalledWith(3, [1, 2, 3]);
    expect(props.onSelect).not.toHaveBeenCalled();
  });
  it("keeps native file dragging silent and permits the next ordinary click", () => {
    const props = setup();
    const row = screen.getByRole("button", { name: "选择 row-1.wav" });
    fireEvent.dragStart(row);
    fireEvent.click(row);
    expect(props.onTransfer).toHaveBeenCalledWith([1]);
    expect(props.onSelect).not.toHaveBeenCalled();
    fireEvent.pointerDown(row, { button: 0 });
    fireEvent.click(row);
    expect(props.onSelect).toHaveBeenCalledWith(props.view.results[0]);
  });

  it("allows Enter activation after a drag ended outside the row without a click", () => {
    const props = setup();
    const row = screen.getByRole("button", { name: "选择 row-1.wav" });
    fireEvent.dragStart(row);
    fireEvent.keyDown(row, { key: "Enter" });
    fireEvent.click(row, { detail: 0 });
    expect(props.onSelect).toHaveBeenCalledWith(props.view.results[0]);
    expect(props.onTransfer).toHaveBeenCalledTimes(1);
  });

  it("moves keyboard audition and focus within the visible result page", () => {
    const props = setup();
    const first = screen.getByRole("button", { name: "选择 row-1.wav" });
    const second = screen.getByRole("button", { name: "选择 row-2.wav" });
    first.focus();
    fireEvent.keyDown(first, { key: "ArrowDown" });
    expect(props.onSelect).toHaveBeenLastCalledWith(props.view.results[1]);
    expect(second).toHaveFocus();
    fireEvent.keyDown(second, { key: "End" });
    expect(props.onSelect).toHaveBeenLastCalledWith(props.view.results[2]);
    fireEvent.keyDown(screen.getByRole("button", { name: "选择 row-3.wav" }), { key: "Home" });
    expect(first).toHaveFocus();
    expect(props.onSelect).toHaveBeenLastCalledWith(props.view.results[0]);
    expect(props.onPage).not.toHaveBeenCalled();
    expect(props.onCheck).not.toHaveBeenCalled();
  });

  it("does not repeat audition at page boundaries or consume modified and composing keys", () => {
    const props = setup();
    const row = screen.getByRole("button", { name: "选择 row-1.wav" });
    fireEvent.keyDown(row, { key: "ArrowUp" });
    fireEvent.keyDown(row, { key: "Home" });
    fireEvent.keyDown(row, { key: "ArrowDown", shiftKey: true });
    fireEvent.keyDown(row, { key: "ArrowDown", isComposing: true });
    fireEvent.keyDown(row, { key: "ArrowDown", keyCode: 229 });
    expect(props.onSelect).not.toHaveBeenCalled();
  });

  it("does not submit a Chinese column name while Enter confirms IME composition", () => {
    const props = setup();
    fireEvent.click(screen.getByRole("button", { name: "重命名结果栏 Main" }));
    const input = screen.getByRole("textbox", { name: "结果栏名称 Main" });
    fireEvent.change(input, { target: { value: "护甲摩擦" } });
    fireEvent.keyDown(input, { key: "Enter", isComposing: true });
    expect(props.onConfigure).not.toHaveBeenCalled();
    expect(input).toBeInTheDocument();
    fireEvent.keyDown(input, { key: "Enter", keyCode: 229 });
    expect(props.onConfigure).not.toHaveBeenCalled();
    fireEvent.keyDown(input, { key: "Enter" });
    expect(props.onConfigure).toHaveBeenCalledWith({ name: "护甲摩擦" });
  });
});

describe("result feedback", () => {
  it("shows a pending first request rather than a false no-matches message", () => {
    setup({ results: [], isSearching: true });
    expect(screen.getByRole("heading", { name: "正在检索…" })).toBeVisible();
    expect(screen.queryByText("没有匹配的素材")).not.toBeInTheDocument();
    expect(screen.queryByText("正在读取素材…")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "聚焦结果栏 Main" })).toHaveTextContent(/^Main$/);
    expect(screen.getByRole("status", { name: "结果加载状态 Main" })).toHaveClass("workbench-visually-hidden");
    expect(screen.getByLabelText("结果内容 Main")).toHaveAttribute("aria-busy", "true");
  });

  it("does not describe a failed request as an empty successful search", () => {
    setup({ results: [], error: "worker disconnected" });
    expect(screen.getByRole("heading", { name: "检索未完成" })).toBeVisible();
    expect(screen.queryByText("没有匹配的素材")).not.toBeInTheDocument();
  });

  it("identifies retained rows while waiting and keeps snapshot instructions collapsed", () => {
    const props = setup({ isSearching: true, searchInfo: { results: [], total: 3, hasMore: false, elapsedMs: 12, warning: null, totalIsExact: true } });
    expect(screen.getByText("正在检索，当前仍显示上次结果")).toBeVisible();
    expect(screen.getByRole("button", { name: "聚焦结果栏 Main" })).toHaveTextContent(/^Main$/);
    expect(screen.getByRole("status", { name: "结果加载状态 Main" })).not.toHaveClass("workbench-visually-hidden");
    expect(screen.getByRole("button", { name: "选择 row-1.wav" })).toBeVisible();
    expect(props.onSelect).not.toHaveBeenCalled();
    const help = screen.getByText("结果说明").closest("details");
    expect(help).not.toHaveAttribute("open");
    expect(screen.getByText(/未保存结果可能在缓存淘汰或后台重启后失效/)).not.toBeVisible();
    fireEvent.click(screen.getByText("结果说明"));
    expect(screen.getByText(/未保存结果可能在缓存淘汰或后台重启后失效/)).toBeVisible();
  });

  it("keeps the loading announcement outside the busy rows and mounts it before updates", () => {
    const props = setup();
    const announcement = screen.getByRole("status", { name: "结果加载状态 Main" });
    expect(announcement.closest('[aria-busy="true"]')).toBeNull();
    expect(announcement).toBeEmptyDOMElement();
    expect(screen.getByLabelText("结果内容 Main")).toHaveAttribute("aria-busy", "false");
    expect(props.onSelect).not.toHaveBeenCalled();
  });

  it("reserves the sticky header when keyboard scrolling rows into view", () => {
    expect(workbenchCss).toMatch(/\.workbench-frame \.result-table\s*\{[^}]*scroll-padding-top:\s*26px/);
  });
});

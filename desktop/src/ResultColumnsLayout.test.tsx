import { StrictMode, useEffect, useState } from "react";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import ResultColumnsLayout, { type ResultColumnsLayoutProps } from "./ResultColumnsLayout";
import type { ResultColumnDescriptor } from "./result-column-layout";
import resultColumnsCss from "./styles/result-columns.css?inline";

const columns: readonly ResultColumnDescriptor[] = Object.freeze([
  Object.freeze({ id: "main", name: "主栏", pinned: false, collapsed: false }),
  Object.freeze({ id: "door", name: "门声", pinned: false, collapsed: false }),
  Object.freeze({ id: "metal", name: "金属", pinned: true, collapsed: false }),
  Object.freeze({ id: "wind", name: "风声", pinned: false, collapsed: false }),
]);

let resizeCallback: ResizeObserverCallback;
const observe = vi.fn();
const disconnect = vi.fn();

function rectangle(width: number, left = 0): DOMRect {
  return { width, left, right: left + width, top: 0, bottom: 200, height: 200, x: left, y: 0, toJSON: () => ({}) };
}

function layoutElement() {
  return screen.getByRole("group", { name: "结果栏布局" });
}

function pane(id: string): HTMLElement {
  return layoutElement().querySelector<HTMLElement>(`[data-result-column-id="${id}"]`)!;
}

function visibleIds() {
  return [...layoutElement().querySelectorAll<HTMLElement>("[data-result-column-id]")]
    .filter((element) => !element.hidden).map((element) => element.dataset.resultColumnId);
}

function resize(width: number, target = layoutElement()) {
  const entry: ResizeObserverEntry = {
    target,
    contentRect: rectangle(width),
    borderBoxSize: [{ inlineSize: width, blockSize: 200 }],
    contentBoxSize: [{ inlineSize: width, blockSize: 200 }],
    devicePixelContentBoxSize: [{ inlineSize: width, blockSize: 200 }],
  };
  act(() => resizeCallback([entry], { observe, disconnect, unobserve: vi.fn() }));
}

function setup(overrides: Partial<ResultColumnsLayoutProps> = {}) {
  const props: ResultColumnsLayoutProps = {
    columns,
    focusedId: "main",
    onFocus: vi.fn(),
    onReorder: vi.fn(),
    renderColumn: (id) => <input aria-label={`栏内草稿 ${id}`} defaultValue={id} />,
    ...overrides,
  };
  return { props, ...render(<ResultColumnsLayout {...props} />) };
}

beforeEach(() => {
  vi.stubGlobal("innerWidth", 1200);
  vi.stubGlobal("PointerEvent", class extends MouseEvent {
    readonly pointerId: number;
    readonly isPrimary: boolean;
    constructor(type: string, options: PointerEventInit = {}) {
      super(type, options);
      this.pointerId = options.pointerId ?? 1;
      this.isPrimary = options.isPrimary ?? true;
    }
  });
  vi.stubGlobal("DragEvent", MouseEvent);
  observe.mockClear();
  disconnect.mockClear();
  vi.stubGlobal("ResizeObserver", class {
    constructor(callback: ResizeObserverCallback) { resizeCallback = callback; }
    observe = observe;
    disconnect = disconnect;
    unobserve = vi.fn();
  });
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("ResultColumnsLayout", () => {
  it("uses the project palette without undefined tokens or hard-coded color fallbacks", () => {
    for (const token of ["--mint", "--mint-dim", "--line", "--surface-2", "--text-muted"]) {
      expect(resultColumnsCss).toContain(`var(${token})`);
    }
    expect(resultColumnsCss).not.toMatch(/--(?:accent|border|surface-raised)\b|#[\da-f]{3,8}\b/i);
  });

  it("observes the central wrapper, not the window, and keeps all panes mounted", () => {
    setup();
    expect(observe).toHaveBeenCalledWith(layoutElement());
    expect(visibleIds()).toEqual(["main", "door", "metal", "wind"]);
    expect(layoutElement().style.gridTemplateColumns).toBe("minmax(0, 1fr) minmax(0, 1fr) minmax(0, 1fr) minmax(0, 1fr)");
    resize(600);
    expect(visibleIds()).toEqual(["main", "metal"]);
    expect(pane("door")).toHaveAttribute("hidden");
    expect(screen.getByLabelText("栏内草稿 door")).toBeInTheDocument();
    expect(screen.getAllByRole("separator")).toHaveLength(1);
    resize(900);
    expect(visibleIds()).toHaveLength(3);
    resize(1200);
    expect(visibleIds()).toEqual(["main", "door", "metal", "wind"]);
  });

  it("uses available initial DOM geometry and treats an observed zero width as real", () => {
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
      return rectangle(this.getAttribute("aria-label") === "结果栏布局" ? 600 : 0);
    });
    setup();
    expect(visibleIds()).toEqual(["main", "metal"]);
    resize(0);
    expect(visibleIds()).toEqual(["main"]);
    fireEvent(window, new Event("resize"));
    expect(visibleIds()).toEqual(["main"]);
  });

  it("falls back to innerWidth only when geometry is unavailable", () => {
    vi.stubGlobal("ResizeObserver", undefined);
    vi.stubGlobal("innerWidth", 900);
    setup();
    expect(visibleIds()).toHaveLength(3);
    vi.stubGlobal("innerWidth", 299);
    fireEvent(window, new Event("resize"));
    expect(visibleIds()).toEqual(["main"]);
  });

  it("ignores observer entries for another surface", () => {
    setup();
    resize(100, document.body);
    expect(visibleIds()).toHaveLength(4);
  });

  it("routes hidden and collapsed nav activation through the parent callback only", () => {
    const descriptors = columns.map((column) => Object.freeze({ ...column, collapsed: column.id === "door" }));
    const { props, rerender } = setup({ columns: descriptors });
    resize(300);
    const nav = screen.getByRole("tablist", { name: "结果栏导航" });
    expect(within(nav).getAllByRole("tab")).toHaveLength(4);
    fireEvent.click(within(nav).getByRole("tab", { name: "切换到结果栏 门声" }));
    expect(props.onFocus).toHaveBeenCalledExactlyOnceWith("door");
    expect(visibleIds()).toEqual(["main"]);
    rerender(<ResultColumnsLayout {...props} focusedId="door" />);
    expect(visibleIds()).toEqual(["door"]);
    expect(descriptors[1].collapsed).toBe(true);
    fireEvent.click(within(nav).getByRole("tab", { name: "切换到结果栏 风声" }));
    expect(props.onFocus).toHaveBeenLastCalledWith("wind");
    expect(props.onReorder).not.toHaveBeenCalled();
  });

  it("roves DOM focus with wrapped arrows without activating a column", () => {
    const { props } = setup();
    const tabs = screen.getAllByRole("tab");
    act(() => tabs[0].focus());
    fireEvent.keyDown(tabs[0], { key: "ArrowLeft" });
    expect(tabs[3]).toHaveFocus();
    expect(tabs.map((tab) => tab.tabIndex)).toEqual([-1, -1, -1, 0]);
    expect(tabs[0]).toHaveAttribute("aria-selected", "true");
    fireEvent.keyDown(tabs[3], { key: "ArrowRight" });
    expect(tabs[0]).toHaveFocus();
    fireEvent.keyDown(tabs[0], { key: "ArrowRight" });
    expect(tabs[1]).toHaveFocus();
    expect(props.onFocus).not.toHaveBeenCalled();
    expect(props.onReorder).not.toHaveBeenCalled();
  });

  it("retains child state, DOM identity and scroll across hide, restore and reorder", () => {
    const mounted = vi.fn();
    const unmounted = vi.fn();
    function StatefulPane({ id }: { id: string }) {
      const [count, setCount] = useState(0);
      useEffect(() => { mounted(id); return () => unmounted(id); }, [id]);
      return <button onClick={() => setCount(count + 1)}>{id}:{count}</button>;
    }
    const { props, rerender } = setup({ renderColumn: (id) => <StatefulPane id={id} /> });
    const original = pane("door");
    original.scrollTop = 85;
    fireEvent.click(screen.getByRole("button", { name: "door:0" }));
    resize(300);
    resize(1200);
    rerender(<ResultColumnsLayout {...props} columns={[...columns].reverse()} />);
    expect(pane("door")).toBe(original);
    expect(original.scrollTop).toBe(85);
    expect(screen.getByRole("button", { name: "door:1" })).toBeVisible();
    expect(visibleIds()).toEqual(["wind", "metal", "door", "main"]);
    expect(mounted).toHaveBeenCalledTimes(4);
    expect(unmounted).not.toHaveBeenCalled();
  });

  it("offers Chinese vertical separators and resizes by exactly 24 pixels using measured pair widths", () => {
    setup({ columns: columns.slice(0, 3) });
    vi.spyOn(pane("main"), "getBoundingClientRect").mockReturnValue(rectangle(500));
    vi.spyOn(pane("door"), "getBoundingClientRect").mockReturnValue(rectangle(300, 500));
    const separator = screen.getByRole("separator", { name: "调整主栏与门声的栏宽" });
    expect(separator).toHaveAttribute("aria-orientation", "vertical");
    expect(separator).toHaveAttribute("tabindex", "0");
    fireEvent.keyDown(separator, { key: "ArrowLeft" });
    expect(layoutElement().style.gridTemplateColumns).toBe("minmax(0, 1.19fr) minmax(0, 0.81fr) minmax(0, 1fr)");
    const unchanged = layoutElement().style.gridTemplateColumns;
    fireEvent.keyDown(separator, { key: "ArrowDown" });
    expect(layoutElement().style.gridTemplateColumns).toBe(unchanged);
  });

  it("positions the separator at the measured pane edge below its rounded header height", () => {
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
      if (this.getAttribute("aria-label") === "结果栏布局") return rectangle(1200, 100);
      if (this.dataset.resultColumnId === "main") return rectangle(400, 100);
      if (this.tagName === "HEADER") return { ...rectangle(400), height: 52.6 };
      return rectangle(0);
    });
    setup({ columns: columns.slice(0, 3), renderColumn: (id) => <section><header>{id}</header><span>结果</span></section> });
    const separator = screen.getByRole("separator", { name: "调整主栏与门声的栏宽" });
    expect(separator.style.left).toBe("397px");
    expect(separator.style.top).toBe("53px");
  });

  it("clamps mouse dragging, resets only that pair and removes move listeners on release", () => {
    setup({ columns: columns.slice(0, 3) });
    const separator = screen.getByRole("separator", { name: "调整主栏与门声的栏宽" });
    fireEvent.mouseDown(separator, { button: 0, clientX: 400 });
    fireEvent.mouseMove(document, { clientX: 2000 });
    expect(layoutElement().style.gridTemplateColumns).toBe("minmax(0, 1.25fr) minmax(0, 0.75fr) minmax(0, 1fr)");
    fireEvent.mouseUp(document);
    fireEvent.mouseMove(document, { clientX: -2000 });
    expect(layoutElement().style.gridTemplateColumns).toBe("minmax(0, 1.25fr) minmax(0, 0.75fr) minmax(0, 1fr)");
    fireEvent.doubleClick(separator);
    expect(layoutElement().style.gridTemplateColumns).toBe("minmax(0, 1fr) minmax(0, 1fr) minmax(0, 1fr)");
  });

  it("handles pointer dragging and cancels it without accepting compatibility mouse events", () => {
    setup({ columns: columns.slice(0, 3) });
    const separator = screen.getByRole("separator", { name: "调整主栏与门声的栏宽" });
    fireEvent.pointerDown(separator, { button: 0, clientX: 400 });
    fireEvent.mouseDown(separator, { button: 0, clientX: 900 });
    fireEvent.pointerMove(document, { clientX: 300 });
    expect(layoutElement().style.gridTemplateColumns).toBe("minmax(0, 0.75fr) minmax(0, 1.25fr) minmax(0, 1fr)");
    fireEvent.pointerCancel(document);
    fireEvent.pointerMove(document, { clientX: 600 });
    fireEvent.mouseMove(document, { clientX: 600 });
    expect(layoutElement().style.gridTemplateColumns).toBe("minmax(0, 0.75fr) minmax(0, 1.25fr) minmax(0, 1fr)");
  });

  it("intentionally no-ops undersized actual pairs for arrows, mouse and pointer", () => {
    setup({ columns: columns.slice(0, 2) });
    vi.spyOn(pane("main"), "getBoundingClientRect").mockReturnValue(rectangle(250));
    vi.spyOn(pane("door"), "getBoundingClientRect").mockReturnValue(rectangle(349));
    const separator = screen.getByRole("separator");
    const initial = layoutElement().style.gridTemplateColumns;
    fireEvent.keyDown(separator, { key: "ArrowRight" });
    fireEvent.mouseDown(separator, { button: 0, clientX: 250 });
    fireEvent.mouseMove(document, { clientX: 350 });
    fireEvent.mouseUp(document);
    fireEvent.pointerDown(separator, { button: 0, clientX: 250 });
    fireEvent.pointerMove(document, { clientX: 350 });
    fireEvent.pointerUp(document);
    expect(layoutElement().style.gridTemplateColumns).toBe(initial);
  });

  it("uses a measured zero-width pane when its adjacent pane has real geometry", () => {
    setup({ columns: columns.slice(0, 3) });
    vi.spyOn(pane("main"), "getBoundingClientRect").mockReturnValue(rectangle(0));
    vi.spyOn(pane("door"), "getBoundingClientRect").mockReturnValue(rectangle(800));
    fireEvent.keyDown(screen.getByRole("separator", { name: "调整主栏与门声的栏宽" }), { key: "ArrowRight" });
    expect(layoutElement().style.gridTemplateColumns).toBe("minmax(0, 0.75fr) minmax(0, 1.25fr) minmax(0, 1fr)");
  });

  it("keeps pair weights through temporary hiding while a single pane uses one fraction", () => {
    setup({ columns: columns.slice(0, 3) });
    fireEvent.keyDown(screen.getByRole("separator", { name: "调整主栏与门声的栏宽" }), { key: "ArrowRight" });
    const resized = layoutElement().style.gridTemplateColumns;
    resize(200);
    expect(layoutElement().style.gridTemplateColumns).toBe("minmax(0, 1fr)");
    resize(1200);
    expect(layoutElement().style.gridTemplateColumns).toBe(resized);
  });

  it("ignores other pointers and non-left buttons, ending the owning pointer on release", () => {
    setup({ columns: columns.slice(0, 3) });
    const separator = screen.getByRole("separator", { name: "调整主栏与门声的栏宽" });
    const initial = layoutElement().style.gridTemplateColumns;
    fireEvent.mouseDown(separator, { button: 2, clientX: 400 });
    fireEvent.mouseMove(document, { clientX: 500 });
    expect(layoutElement().style.gridTemplateColumns).toBe(initial);
    fireEvent.pointerDown(separator, { button: 0, clientX: 400, pointerId: 10 });
    fireEvent.pointerMove(document, { clientX: 500, pointerId: 11 });
    fireEvent.pointerUp(document, { pointerId: 11 });
    expect(layoutElement().style.gridTemplateColumns).toBe(initial);
    fireEvent.pointerMove(document, { clientX: 500, pointerId: 10 });
    expect(layoutElement().style.gridTemplateColumns).toBe("minmax(0, 1.25fr) minmax(0, 0.75fr) minmax(0, 1fr)");
    fireEvent.pointerUp(document, { pointerId: 10 });
    fireEvent.pointerMove(document, { clientX: 300, pointerId: 10 });
    expect(layoutElement().style.gridTemplateColumns).toBe("minmax(0, 1.25fr) minmax(0, 0.75fr) minmax(0, 1fr)");
  });

  it("cancels active resizing when geometry or the column set changes", () => {
    const { props, rerender } = setup({ columns: columns.slice(0, 3) });
    fireEvent.mouseDown(screen.getByRole("separator", { name: "调整主栏与门声的栏宽" }), { button: 0, clientX: 400 });
    resize(900);
    fireEvent.mouseMove(document, { clientX: 500 });
    expect(layoutElement().style.gridTemplateColumns).toBe("minmax(0, 1fr) minmax(0, 1fr) minmax(0, 1fr)");
    fireEvent.mouseDown(screen.getByRole("separator", { name: "调整主栏与门声的栏宽" }), { button: 0, clientX: 300 });
    rerender(<ResultColumnsLayout {...props} columns={[columns[0], columns[2]]} />);
    fireEvent.mouseMove(document, { clientX: 100 });
    expect(layoutElement().style.gridTemplateColumns).toBe("minmax(0, 1fr) minmax(0, 1fr)");
  });

  it("reorders with captured source ID and the target midpoint, never transfer payload or focus", () => {
    const { props } = setup();
    const source = screen.getByRole("tab", { name: "切换到结果栏 金属" });
    const target = screen.getByRole("tab", { name: "切换到结果栏 主栏" });
    vi.spyOn(target, "getBoundingClientRect").mockReturnValue(rectangle(100, 100));
    const dataTransfer = { setData: vi.fn(), getData: vi.fn(() => "wind"), effectAllowed: "none", dropEffect: "none" };
    fireEvent.dragStart(source, { dataTransfer });
    fireEvent.dragOver(target, { dataTransfer, clientX: 149 });
    fireEvent.drop(target, { dataTransfer, clientX: 149 });
    expect(props.onReorder).toHaveBeenLastCalledWith("metal", "main", true);
    fireEvent.dragStart(source, { dataTransfer });
    fireEvent.drop(target, { dataTransfer, clientX: 150 });
    expect(props.onReorder).toHaveBeenLastCalledWith("metal", "main", false);
    expect(props.onReorder).toHaveBeenCalledTimes(2);
    expect(dataTransfer.getData).not.toHaveBeenCalled();
    expect(props.onFocus).not.toHaveBeenCalled();
    expect(visibleIds()).toEqual(["main", "door", "metal", "wind"]);
  });

  it("ignores external, self, cancelled and removed-source drags", () => {
    const { props, rerender } = setup();
    const target = screen.getByRole("tab", { name: "切换到结果栏 主栏" });
    const source = screen.getByRole("tab", { name: "切换到结果栏 门声" });
    fireEvent.drop(target, { clientX: 1 });
    fireEvent.dragStart(target);
    fireEvent.drop(target, { clientX: 1 });
    fireEvent.dragStart(source);
    fireEvent.dragEnd(source);
    fireEvent.drop(target, { clientX: 1 });
    fireEvent.dragStart(source);
    rerender(<ResultColumnsLayout {...props} columns={columns.filter((column) => column.id !== "door")} />);
    fireEvent.drop(target, { clientX: 1 });
    expect(props.onReorder).not.toHaveBeenCalled();
  });

  it("disconnects observers and active gestures on unmount", () => {
    const { unmount } = setup();
    const removeListener = vi.spyOn(document, "removeEventListener");
    fireEvent.mouseDown(screen.getAllByRole("separator")[0], { button: 0, clientX: 300 });
    unmount();
    expect(disconnect).toHaveBeenCalledOnce();
    expect(removeListener).toHaveBeenCalledWith("mousemove", expect.any(Function));
    expect(removeListener).toHaveBeenCalledWith("mouseup", expect.any(Function));
  });

  it("handles zero or one column without navigation or separators", () => {
    const { props, rerender } = setup({ columns: columns.slice(0, 1) });
    expect(screen.queryByRole("tablist")).not.toBeInTheDocument();
    expect(screen.queryByRole("separator")).not.toBeInTheDocument();
    expect(visibleIds()).toEqual(["main"]);
    rerender(<ResultColumnsLayout {...props} columns={[]} focusedId={null} />);
    expect(visibleIds()).toEqual([]);
  });

  it("works under StrictMode without persisting layout", () => {
    const persist = vi.spyOn(Storage.prototype, "setItem");
    render(<StrictMode><ResultColumnsLayout columns={columns} focusedId="main" onFocus={vi.fn()} onReorder={vi.fn()} renderColumn={(id) => <span>{id}</span>} /></StrictMode>);
    resize(300);
    resize(1200);
    expect(visibleIds()).toEqual(["main", "door", "metal", "wind"]);
    expect(persist).not.toHaveBeenCalled();
  });
});

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import SearchHistoryDrawer from "../SearchHistoryDrawer";
import type { SearchNode } from "../search-model";

const styles = import.meta.glob<string>("./*.css", { eager: true, query: "?raw", import: "default" });
const appStyles = ["./tokens.css", "./app.css", "./workbench.css", "./visible-workbench.css", "./blue-gray.css"];
let stylesheet: HTMLStyleElement;

beforeEach(() => {
  stylesheet = document.createElement("style");
  stylesheet.textContent = [...Object.entries(styles).filter(([name]) => !appStyles.includes(name)).map(([, css]) => css), ...appStyles.map((name) => styles[name])].join("\n");
  document.head.append(stylesheet);
});

afterEach(() => stylesheet.remove());

describe("compact history and refinement CSS geometry", () => {
  it.each(["全部标签", "全部播放列表", "全部格式", "全部声道"])("reserves a full line box, padding and native arrow width for %s", (label) => {
    render(<div className="workbench-frame"><section className="refinement-panel"><section className="organization-search-options"><div className="extra-search-controls"><select aria-label={label}><option>{label}</option></select></div></section></section></div>);
    const css = getComputedStyle(screen.getByRole("combobox", { name: label }));
    const contentHeight = parseFloat(css.height) - parseFloat(css.paddingTop) - parseFloat(css.paddingBottom) - parseFloat(css.borderTopWidth) - parseFloat(css.borderBottomWidth);
    expect(css.boxSizing).toBe("border-box");
    expect(contentHeight).toBeGreaterThanOrEqual(parseFloat(css.fontSize) * 1.4);
    expect(parseFloat(css.lineHeight)).toBeGreaterThanOrEqual(parseFloat(css.fontSize) * 1.4);
    expect(contentHeight).toBeGreaterThanOrEqual(parseFloat(css.lineHeight));
    expect(parseFloat(css.minHeight)).toBeGreaterThanOrEqual(28);
    expect(parseFloat(css.paddingTop)).toBeLessThanOrEqual(4);
    expect(parseFloat(css.minWidth)).toBeGreaterThanOrEqual(96);
    expect(parseFloat(css.maxWidth)).toBeGreaterThanOrEqual(parseFloat(css.minWidth));
    expect(css.flexShrink).toBe("0");
  });

  it("wraps technical filter rows rather than squeezing selects and leaves unrelated selects alone", () => {
    render(<div className="workbench-frame"><section className="refinement-panel"><div className="extra-search-controls" data-testid="filters"><select aria-label="技术筛选"><option>全部声道</option></select></div></section><div className="extra-search-controls"><select aria-label="其他页面"><option>不改变</option></select></div></div>);
    expect(getComputedStyle(screen.getByTestId("filters")).flexWrap).toBe("wrap");
    expect(getComputedStyle(screen.getByRole("combobox", { name: "其他页面" })).paddingTop).toBe("7px");
    expect(screen.getByRole("combobox", { name: "技术筛选" })).not.toHaveAttribute("size");
    expect(screen.getByRole("combobox", { name: "技术筛选" })).not.toHaveAttribute("multiple");
  });

  it.each([180, 210])("keeps saved rows at 28px in a %spx sidebar with bounded indentation and scrollable icon actions", (width) => {
    const nodes: SearchNode[] = Array.from({ length: 12 }, (_, depth) => ({
      id: `node-${depth}`, key: `node-${depth}`, sessionId: `session-${depth}`, parentId: depth ? `node-${depth - 1}` : null,
      title: `长标题搜索记录-${depth}`, options: { query: "wind", mode: "audio", sort: "name", filters: {} },
      total: 123456789, offset: 0, selectedId: null, scrollTop: 0, persistence: "saved",
    }));
    render(<div className="workbench-frame" style={{ width: 1280 }}><aside style={{ width }}><SearchHistoryDrawer state={{ nodes, status: "supported", error: null }} activeId={null} searching={false} onActivate={vi.fn()} onRestore={vi.fn()} onRefresh={vi.fn()} onUpdate={vi.fn()} onRetry={vi.fn()} onReload={vi.fn()} onDelete={vi.fn()} onOpenColumn={vi.fn()} /></aside></div>);
    const history = screen.getByRole("region", { name: "搜索记录" });
    const scroll = screen.getByRole("region", { name: "搜索记录列表" });
    expect(getComputedStyle(history).maxHeight).toBe("200px");
    expect(getComputedStyle(scroll).overflowY).toBe("auto");
    const groups = history.querySelectorAll<HTMLUListElement>('ul[role="group"]');
    const indent = [...groups].reduce((total, group) => {
      const css = getComputedStyle(group);
      return total + parseFloat(css.marginLeft) + parseFloat(css.paddingLeft) + (parseFloat(css.borderLeftWidth) || 0);
    }, 0);
    expect(indent).toBeLessThanOrEqual(12);
    const actions = screen.getByRole("group", { name: "搜索操作 长标题搜索记录-11" });
    const actionCss = getComputedStyle(actions);
    expect(actionCss.display).toBe("flex");
    expect(actionCss.flexWrap).toBe("nowrap");
    expect(actionCss.borderLeftWidth).toBe("0px");
    expect(actionCss.position).toBe("absolute");
    expect(actionCss.opacity).toBe("0");
    expect(actionCss.pointerEvents).toBe("none");
    expect(actionCss.overflowX).toBe("auto");
    const row = actions.closest(".persistent-search-tree__row")!;
    expect(getComputedStyle(row).height).toBe("28px");
    expect(getComputedStyle(row).boxSizing).toBe("border-box");
    const buttons = within(actions).getAllByRole("button");
    expect(buttons).toHaveLength(4);
    expect(screen.getByRole("button", { name: "删除搜索分支 长标题搜索记录-11" })).toBeVisible();
    for (const button of buttons) {
      const css = getComputedStyle(button);
      expect(button).not.toBeVisible();
      expect(button).toHaveAttribute("aria-label");
      expect(button).not.toHaveAttribute("tabindex", "-1");
      expect(css.whiteSpace).toBe("nowrap");
    }
    const titleCss = getComputedStyle(screen.getByRole("button", { name: "切换搜索 长标题搜索记录-11" }));
    expect(titleCss.minWidth).toBe("0px");
    expect(titleCss.textOverflow).toBe("ellipsis");
    expect(screen.getByLabelText("搜索模式 长标题搜索记录-11")).toHaveTextContent("声");
    expect(screen.getByLabelText("搜索模式 长标题搜索记录-11")).toHaveAttribute("title", "以声搜声");
    expect(screen.getByLabelText("搜索结果数量 长标题搜索记录-11")).toHaveTextContent((123456789).toLocaleString());
    expect(within(scroll).getAllByRole("group", { name: /^搜索操作 / })).toHaveLength(12);
    expect(within(scroll).queryByRole("button", { name: /^搜索操作 / })).not.toBeInTheDocument();
  });

  it("keeps selected titles unobscured and keyboard actions reachable without activating ancestors or search", async () => {
    const nodes: SearchNode[] = ["root", "child"].map((id, index) => ({ id, key: id, sessionId: id, parentId: index ? "root" : null,
      title: id, options: { query: id, mode: "keyword", sort: "name", filters: {} }, total: 42, offset: 0, selectedId: null, scrollTop: 0, persistence: "saved" }));
    const onActivate = vi.fn(), onRestore = vi.fn(), onRefresh = vi.fn(), onDelete = vi.fn();
    const props = { state: { nodes, status: "supported" as const, error: null }, activeId: null, searching: false,
      onActivate, onRestore, onRefresh, onDelete, onUpdate: vi.fn(), onRetry: vi.fn(), onReload: vi.fn(), onOpenColumn: vi.fn() };
    const view = render(<SearchHistoryDrawer {...props} />);
    const actions = screen.getByRole("group", { name: "搜索操作 child" });
    expect(actions).not.toBeVisible();
    view.rerender(<SearchHistoryDrawer {...props} activeId="child" />);
    expect(actions).not.toBeVisible();
    expect(screen.getByRole("button", { name: "切换搜索 child" })).toBeVisible();
    expect(screen.getByRole("group", { name: "搜索操作 root" })).not.toBeVisible();
    view.rerender(<SearchHistoryDrawer {...props} />);
    screen.getByRole("button", { name: "切换搜索 child" }).focus();
    const user = userEvent.setup();
    for (const label of ["恢复搜索 child", "重新执行搜索 child", "重命名搜索 child", "新栏打开搜索 child", "显示记录操作 child", "删除搜索分支 child"]) {
      await user.tab();
      expect(screen.getByRole("button", { name: label })).toHaveFocus();
    }
    await user.keyboard("{Enter}");
    expect(onDelete).toHaveBeenCalledExactlyOnceWith("child");
    expect(onActivate).not.toHaveBeenCalled();
    expect(onRestore).not.toHaveBeenCalled();
    expect(onRefresh).not.toHaveBeenCalled();
    const css = styles["./search-history.css"];
    expect(css).toMatch(/\.search-tree-actions:focus-within/);
    expect(css).toContain(".persistent-search-tree__row:has(> .search-tree-tools:hover) .search-tree-actions");
    expect(css).not.toContain(".persistent-search-tree__row:hover .search-tree-actions");
  });
});

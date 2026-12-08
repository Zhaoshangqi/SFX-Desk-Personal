import { historyAction, revealHistoryActions } from "./test/history-actions";
import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ComponentProps } from "react";
import { describe, expect, it, vi } from "vitest";
import SearchHistoryDrawer from "./SearchHistoryDrawer";
import type { SearchNode } from "./search-model";

const node = (id: string, patch: Partial<SearchNode> = {}): SearchNode => ({
  id, key: id, parentId: null, sessionId: `session-${id}`, title: id,
  options: { query: id, mode: "keyword", sort: "name", filters: {} },
  total: 42, offset: 0, selectedId: null, scrollTop: 0, persistence: "saved", ...patch,
});
const propsFor = (nodes: SearchNode[] = [node("root")]) => ({
  state: { nodes, status: "supported", error: null }, activeId: nodes[0]?.id ?? null, searching: false,
  onActivate: vi.fn(), onRestore: vi.fn(), onRefresh: vi.fn(), onUpdate: vi.fn(),
  onRetry: vi.fn(), onReload: vi.fn(), onDelete: vi.fn(), onOpenColumn: vi.fn(),
} satisfies ComponentProps<typeof SearchHistoryDrawer>);

describe("always-visible search history", () => {
  it("keeps management actions off the header until its menu opens", () => {
    render(<SearchHistoryDrawer {...propsFor()} />);
    const menu = screen.getByRole("button", { name: "搜索记录管理" });
    expect(menu).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("button", { name: "清空记录" })).not.toBeInTheDocument();
    fireEvent.click(menu);
    expect(historyAction("批量删除")).toHaveFocus();
    fireEvent.keyDown(historyAction("批量删除"), { key: "Escape" });
    expect(menu).toHaveAttribute("aria-expanded", "false");
    expect(menu).toHaveFocus();
  });
  it("requires renewed confirmation when a new child would be deleted", async () => {
    const props = propsFor();
    const view = render(<SearchHistoryDrawer {...props} />);
    fireEvent.click(historyAction("清空记录"));
    view.rerender(<SearchHistoryDrawer {...props} state={{ ...props.state, nodes: [node("root"), node("child", { parentId: "root" })] }} />);
    fireEvent.click(screen.getByRole("button", { name: "确认删除" }));
    expect(props.onDelete).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent("子搜索记录已变化");
    await userEvent.click(screen.getByRole("button", { name: "确认删除" }));
    expect(props.onDelete).toHaveBeenCalledExactlyOnceWith("root");
  });

  it("prevents duplicate submissions and shows failures without hiding records", async () => {
    let finish!: (success: boolean) => void;
    const props = propsFor([node("root"), node("other")]);
    const onDeleteMany = vi.fn(() => new Promise<boolean>((resolve) => { finish = resolve; }));
    render(<SearchHistoryDrawer {...props} onDeleteMany={onDeleteMany} />);
    fireEvent.click(historyAction("清空记录"));
    const confirm = screen.getByRole("button", { name: "确认删除" });
    fireEvent.click(confirm); fireEvent.click(confirm);
    expect(onDeleteMany).toHaveBeenCalledExactlyOnceWith(["root", "other"]);
    finish(false);
    expect(await screen.findByRole("alert")).toHaveTextContent("部分记录未删除");
    expect(screen.getByRole("treeitem", { name: "搜索节点 root" })).toBeVisible();
    expect(historyAction("清空记录")).toBeEnabled();
  });
  it("places delete at the end of the row menu and confirms child scope", () => {
    const props = propsFor([node("root"), node("child", { parentId: "root" })]);
    render(<SearchHistoryDrawer {...props} />);
    const remove = historyAction("删除搜索分支 root");
    expect(remove.closest(".history-menu-panel")?.lastElementChild).toBe(remove);
    fireEvent.click(remove);
    expect(props.onDelete).not.toHaveBeenCalled();
    expect(screen.getByRole("group", { name: "确认删除搜索记录" })).toHaveTextContent("2 条");
    fireEvent.click(screen.getByRole("button", { name: "取消删除" }));
    expect(props.onDelete).not.toHaveBeenCalled();
  });

  it("deduplicates selected descendants and waits for deletion confirmation", async () => {
    const props = propsFor([node("root"), node("child", { parentId: "root" }), node("other")]);
    render(<SearchHistoryDrawer {...props} />);
    fireEvent.click(historyAction("批量删除"));
    fireEvent.click(screen.getByRole("checkbox", { name: "选择搜索记录 root" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "选择搜索记录 child" }));
    fireEvent.click(screen.getByRole("button", { name: "删除所选" }));
    expect(props.onDelete).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "确认删除" }));
    expect(props.onDelete).toHaveBeenCalledExactlyOnceWith("root");
  });

  it("clears only records present when confirmation opened", async () => {
    const props = propsFor([node("root")]);
    const view = render(<SearchHistoryDrawer {...props} />);
    fireEvent.click(historyAction("清空记录"));
    view.rerender(<SearchHistoryDrawer {...props} state={{ ...props.state, nodes: [node("root"), node("new")] }} />);
    await userEvent.click(screen.getByRole("button", { name: "确认删除" }));
    expect(props.onDelete).toHaveBeenCalledExactlyOnceWith("root");
  });
  it("reveals secondary actions from a separate entry without activating a search", () => {
    const props = propsFor();
    render(<SearchHistoryDrawer {...props} />);
    fireEvent.click(screen.getByRole("button", { name: "显示记录操作 root" }));
    expect(historyAction("恢复搜索 root")).toHaveFocus();
    expect(props.onActivate).not.toHaveBeenCalled();
    expect(props.onRestore).not.toHaveBeenCalled();
    expect(props.onRefresh).not.toHaveBeenCalled();
    expect(props.onDelete).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "切换搜索 root" }));
    expect(props.onActivate).toHaveBeenCalledExactlyOnceWith(props.state.nodes[0]);
  });

  it("renders 32 compact title/mode/count rows immediately without a drawer toggle or dialog", () => {
    const props = propsFor(Array.from({ length: 32 }, (_, index) => node(`search-${index}`)));
    render(<SearchHistoryDrawer {...props} />);
    const history = screen.getByRole("region", { name: "搜索记录" });
    expect(within(history).getByRole("heading", { name: "搜索记录" })).toBeVisible();
    expect(within(history).getAllByRole("treeitem")).toHaveLength(32);
    expect(screen.getByRole("status", { name: "搜索历史摘要" })).toHaveTextContent("32 条");
    const row = within(history).getByRole("treeitem", { name: "搜索节点 search-31" });
    expect(within(row).getByRole("button", { name: "切换搜索 search-31" })).toBeVisible();
    expect(within(row).getByLabelText("搜索模式 search-31")).toHaveTextContent("词");
    expect(within(row).getByLabelText("搜索结果数量 search-31")).toHaveTextContent("42");
    expect(within(history).getAllByRole("group", { name: /^搜索操作 / })).toHaveLength(32);
    expect(within(history).queryByRole("button", { name: /^搜索操作 / })).not.toBeInTheDocument();
    const labels = ["恢复搜索 search-31", "重新执行搜索 search-31", "重命名搜索 search-31", "新栏打开搜索 search-31", "删除搜索分支 search-31"];
    for (const label of labels) expect(within(row).queryByRole("button", { name: label })).not.toBeInTheDocument();
    revealHistoryActions(within(row).getByRole("group", { name: "搜索操作 search-31" }));
    for (const label of labels) expect(within(row).getByRole("button", { name: label })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "搜索历史 / 搜索树" })).not.toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(props.onActivate).not.toHaveBeenCalled();
    expect(props.onRestore).not.toHaveBeenCalled();
    expect(props.onRefresh).not.toHaveBeenCalled();
  });

  it("keeps an empty history visible and does not load or search on mount", () => {
    const props = propsFor([]);
    render(<SearchHistoryDrawer {...props} />);
    expect(screen.getByRole("region", { name: "搜索记录" })).toBeVisible();
    expect(screen.getByText("暂无搜索记录")).toBeVisible();
    expect(screen.getByLabelText("搜索历史摘要")).toHaveTextContent("0 条");
    expect(props.onReload).not.toHaveBeenCalled();
    expect(props.onRestore).not.toHaveBeenCalled();
    expect(props.onRefresh).not.toHaveBeenCalled();
  });

  it("bounds the inline section at 200px with one independent, keyboard-focusable scroll area", async () => {
    render(<SearchHistoryDrawer {...propsFor()} />);
    const history = screen.getByRole("region", { name: "搜索记录" });
    expect(history).toHaveClass("search-history");
    const scroll = within(history).getByRole("region", { name: "搜索记录列表" });
    expect(scroll).toHaveAttribute("tabindex", "0");
    expect(scroll).toContainElement(screen.getByRole("tree", { name: "搜索树" }));
    expect(scroll).toContainElement(screen.getByRole("group", { name: "搜索操作 root" }));
    const styles = import.meta.glob<string>("./styles/search-history.css", { query: "?raw", import: "default" });
    expect(styles).toHaveProperty("./styles/search-history.css");
    const css = await styles["./styles/search-history.css"]();
    expect(css.match(/^\.search-history\s*\{([^}]+)\}/m)?.[1]).toMatch(/max-height:\s*200px/);
    const scrollCss = css.match(/^\.search-history__scroll\s*\{([^}]+)\}/m)?.[1];
    expect(scrollCss).toMatch(/min-height:\s*0/);
    expect(scrollCss).toMatch(/overflow-y:\s*auto/);
    expect(scrollCss).toMatch(/overscroll-behavior:\s*contain/);
    expect(css).toMatch(/\.persistent-search-tree\.persistent-search-tree--compact\s*\{[^}]*max-height:\s*none;[^}]*overflow:\s*visible/s);
    expect(css).toMatch(/\.history-menu-panel\s*\{[^}]*position:\s*fixed/s);
  });

  it.each([["keyword", "词", "关键词"], ["semantic", "AI", "语义"], ["hybrid", "AI", "混合"], ["audio", "声", "以声搜声"]])("shows the %s badge with the full mode in its title", (mode, badge, label) => {
    render(<SearchHistoryDrawer {...propsFor([node("root", { options: { query: "root", mode, sort: "name", filters: {} } })])} />);
    expect(screen.getByLabelText("搜索模式 root")).toHaveTextContent(badge);
    expect(screen.getByLabelText("搜索模式 root")).toHaveAttribute("title", label);
  });

  it("keeps normal metadata out of sight and exposes text actions on demand", () => {
    render(<SearchHistoryDrawer {...propsFor()} />);
    const item = screen.getByRole("treeitem", { name: "搜索节点 root" });
    const row = item.querySelector(":scope > .persistent-search-tree__row")!;
    const badge = screen.getByLabelText("搜索模式 root");
    const title = screen.getByRole("button", { name: "切换搜索 root" });
    const count = screen.getByLabelText("搜索结果数量 root");
    expect(row).toContainElement(screen.getByRole("group", { name: "搜索操作 root" }));
    expect(row).toContainElement(screen.getByLabelText("搜索节点保存状态 root"));
    expect(item.children).toHaveLength(1);
    expect(badge.compareDocumentPosition(title) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(title.compareDocumentPosition(count) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(badge).toHaveClass("search-tree-sr-only");
    expect(count).toHaveClass("search-tree-sr-only");
    const group = screen.getByRole("group", { name: "搜索操作 root" });
    expect(within(group).getAllByRole("button")).toHaveLength(1);
    const panel = revealHistoryActions(group).closest(".history-menu-panel")! as HTMLElement;
    for (const action of within(panel).getAllByRole("button")) {
      expect(action).toHaveAttribute("data-history-action");
      expect(action).toHaveAttribute("title");
      expect(action).not.toBeEmptyDOMElement();
    }
  });

  it.each(["temporary", "saving", "failed", "retryable"] as const)("keeps inactive %s status outside the concealed action rail", (persistence) => {
    render(<SearchHistoryDrawer {...propsFor([node("root"), node("other", { persistence })])} />);
    const status = screen.getByLabelText("搜索节点保存状态 other");
    expect(status).toBeVisible();
    expect(status.closest(".history-menu-panel")).toBeNull();
    expect(status.closest(".search-tree-meta")).not.toBeNull();
  });

  it("navigates the menu with arrow keys and returns focus on Escape", () => {
    const props = propsFor();
    render(<SearchHistoryDrawer {...props} />);
    const trigger = screen.getByRole("button", { name: "显示记录操作 root" });
    fireEvent.keyDown(trigger, { key: "ArrowDown" });
    expect(screen.getByRole("button", { name: "恢复搜索 root" })).toHaveFocus();
    fireEvent.keyDown(document.activeElement!, { key: "End" });
    expect(screen.getByRole("button", { name: "删除搜索分支 root" })).toHaveFocus();
    fireEvent.keyDown(document.activeElement!, { key: "Escape" });
    expect(trigger).toHaveFocus();
    expect(screen.queryByRole("button", { name: "删除搜索分支 root" })).not.toBeInTheDocument();
    expect(props.onActivate).not.toHaveBeenCalled();
    expect(props.onRestore).not.toHaveBeenCalled();
    expect(props.onRefresh).not.toHaveBeenCalled();
  });

  it("never searches when the heading, count, node title, or result count changes", () => {
    const props = propsFor();
    const view = render(<SearchHistoryDrawer {...props} />);
    fireEvent.click(screen.getByRole("heading", { name: "搜索记录" }));
    fireEvent.click(screen.getByLabelText("搜索历史摘要"));
    fireEvent.click(screen.getByLabelText("搜索结果数量 root"));
    view.rerender(<SearchHistoryDrawer {...props} state={{ ...props.state, nodes: [node("root", { title: "renamed", total: 12345 }), node("next")] }} />);
    expect(screen.getByLabelText("搜索历史摘要")).toHaveTextContent("2 条");
    expect(screen.getByLabelText("搜索结果数量 renamed")).toHaveTextContent((12345).toLocaleString());
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.getByRole("region", { name: "搜索记录" })).toBeVisible();
    for (const callback of [props.onActivate, props.onRestore, props.onRefresh, props.onUpdate, props.onReload]) expect(callback).not.toHaveBeenCalled();
  });

  it("keeps active restore, rerun, rename, open-column and delete controls accessible and explicit", () => {
    const target = node("root");
    const props = propsFor([target]);
    render(<SearchHistoryDrawer {...props} />);
    const actions = screen.getByRole("group", { name: "搜索操作 root" });
    revealHistoryActions(actions);
    for (const label of ["恢复搜索 root", "重新执行当前搜索", "重命名搜索 root", "新栏打开搜索 root"]) expect(within(actions).getByRole("button", { name: label })).toBeInTheDocument();
    fireEvent.click(within(actions).getByRole("button", { name: "恢复搜索 root" }));
    fireEvent.click(historyAction("重新执行当前搜索"));
    fireEvent.click(historyAction("新栏打开搜索 root"));
    fireEvent.click(historyAction("删除搜索分支 root"));
    expect(props.onRestore).toHaveBeenCalledExactlyOnceWith(target);
    expect(props.onRefresh).toHaveBeenCalledExactlyOnceWith(target);
    expect(props.onOpenColumn).toHaveBeenCalledExactlyOnceWith(target);
    expect(props.onDelete).toHaveBeenCalledExactlyOnceWith("root");
    expect(props.onActivate).not.toHaveBeenCalled();
  });

  it("opens the inactive row menu by keyboard without switching search", async () => {
    const props = propsFor([node("root"), node("other")]);
    render(<SearchHistoryDrawer {...props} activeId={null} />);
    const user = userEvent.setup();
    const actions = screen.getByRole("group", { name: "搜索操作 other" });
    expect(actions).toBeInTheDocument();
    screen.getByRole("button", { name: "切换搜索 other" }).focus();
    await user.tab();
    expect(screen.getByRole("button", { name: "显示记录操作 other" })).toHaveFocus();
    await user.keyboard("{Enter}{End}");
    expect(screen.getByRole("button", { name: "删除搜索分支 other" })).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(props.onDelete).toHaveBeenCalledExactlyOnceWith("other");
    expect(props.onActivate).not.toHaveBeenCalled();
    expect(props.onRestore).not.toHaveBeenCalled();
    expect(props.onRefresh).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("saves trimmed titles, rejects blank titles and cancels inline rename with Escape", () => {
    const props = propsFor();
    render(<SearchHistoryDrawer {...props} />);
    fireEvent.click(historyAction("重命名搜索 root"));
    const input = screen.getByRole("textbox", { name: "搜索节点名称 root" });
    expect(input).toHaveAttribute("maxlength", "120");
    fireEvent.change(input, { target: { value: "   " } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(props.onUpdate).not.toHaveBeenCalled();
    fireEvent.change(input, { target: { value: "  renamed  " } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(props.onUpdate).toHaveBeenCalledExactlyOnceWith("root", { title: "renamed" });
    fireEvent.click(historyAction("重命名搜索 root"));
    fireEvent.change(screen.getByRole("textbox", { name: "搜索节点名称 root" }), { target: { value: "discard" } });
    fireEvent.keyDown(screen.getByRole("textbox", { name: "搜索节点名称 root" }), { key: "Escape" });
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    expect(screen.getByRole("region", { name: "搜索记录" })).toBeVisible();
    expect(props.onUpdate).toHaveBeenCalledTimes(1);
    expect(props.onActivate).not.toHaveBeenCalled();
    expect(props.onRestore).not.toHaveBeenCalled();
    expect(props.onRefresh).not.toHaveBeenCalled();
  });

  it("preserves hierarchy, orphan roots and explicit collapse/expand without searching", () => {
    const props = propsFor([node("root"), node("child", { parentId: "root" }), node("orphan", { parentId: "missing" })]);
    const view = render(<SearchHistoryDrawer {...props} activeId="child" />);
    expect(screen.getByRole("treeitem", { name: "搜索节点 child" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("treeitem", { name: "搜索节点 orphan" })).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "折叠搜索分支 root" }));
    expect(props.onUpdate).toHaveBeenCalledWith("root", { collapsed: true });
    view.rerender(<SearchHistoryDrawer {...props} state={{ ...props.state, nodes: props.state.nodes.map((entry) => entry.id === "root" ? { ...entry, collapsed: true } : entry) }} />);
    expect(screen.queryByRole("treeitem", { name: "搜索节点 child" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "展开搜索分支 root" }));
    expect(props.onUpdate).toHaveBeenCalledWith("root", { collapsed: false });
    expect(props.onActivate).not.toHaveBeenCalled();
    expect(props.onRefresh).not.toHaveBeenCalled();
  });

  it("focuses inline rename and returns keyboard focus to row actions after cancel or save", async () => {
    const props = propsFor();
    render(<SearchHistoryDrawer {...props} />);
    const user = userEvent.setup();
    historyAction("重命名搜索 root").focus();
    await user.keyboard("{Enter}");
    expect(screen.getByRole("textbox", { name: "搜索节点名称 root" })).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(screen.getByRole("button", { name: "显示记录操作 root" })).toHaveFocus();
    expect(props.onUpdate).not.toHaveBeenCalled();
    await user.click(historyAction("重命名搜索 root"));
    await user.clear(screen.getByRole("textbox", { name: "搜索节点名称 root" }));
    await user.keyboard("renamed{Enter}");
    expect(props.onUpdate).toHaveBeenCalledExactlyOnceWith("root", { title: "renamed" });
    expect(screen.getByRole("button", { name: "显示记录操作 root" })).toHaveFocus();
    expect(screen.getByRole("region", { name: "搜索记录" })).toBeVisible();
    expect(props.onActivate).not.toHaveBeenCalled();
    expect(props.onRestore).not.toHaveBeenCalled();
    expect(props.onRefresh).not.toHaveBeenCalled();
  });

  it("preserves multiple-column cursors and accessible actions across explicit activation", () => {
    const props = propsFor([node("root"), node("other")]);
    const cursors = [{ id: "left", name: "结果 1", nodeId: "root", focused: false }, { id: "right", name: "结果 2", nodeId: "root", focused: true }];
    const view = render(<SearchHistoryDrawer {...props} columnCursors={cursors} />);
    expect(screen.getByLabelText("结果栏游标 结果 1")).toBeVisible();
    expect(screen.getByLabelText("结果栏游标 结果 2 当前")).toHaveClass("search-tree-cursor--focused");
    fireEvent.click(screen.getByRole("button", { name: "切换搜索 other" }));
    expect(props.onActivate).toHaveBeenCalledExactlyOnceWith(props.state.nodes[1]);
    expect(props.onRestore).not.toHaveBeenCalled();
    view.rerender(<SearchHistoryDrawer {...props} activeId="other" columnCursors={cursors} />);
    expect(screen.getByRole("group", { name: "搜索操作 other" })).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "搜索操作 root" })).toBeInTheDocument();
    expect(historyAction("重新执行当前搜索")).toBeInTheDocument();
  });

  it("supports the restore-only callback contract", () => {
    const props = propsFor();
    render(<SearchHistoryDrawer {...props} onActivate={undefined} onOpenColumn={undefined} />);
    fireEvent.click(historyAction("恢复搜索 root"));
    expect(props.onRestore).toHaveBeenCalledExactlyOnceWith(props.state.nodes[0]);
    expect(screen.queryByRole("button", { name: "新栏打开搜索 root" })).not.toBeInTheDocument();
  });

  it("keeps every node's actions accessible when returning to an earlier column cursor", () => {
    const props = propsFor([node("root"), node("other"), node("third")]);
    const view = render(<SearchHistoryDrawer {...props} />);
    expect(screen.getByRole("group", { name: "搜索操作 third" })).toBeInTheDocument();
    view.rerender(<SearchHistoryDrawer {...props} activeId="other" />);
    expect(screen.getByRole("group", { name: "搜索操作 other" })).toBeInTheDocument();
    view.rerender(<SearchHistoryDrawer {...props} activeId="root" />);
    expect(screen.getByRole("group", { name: "搜索操作 root" })).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "搜索操作 third" })).toBeInTheDocument();
    expect(screen.getAllByRole("group", { name: /^搜索操作 / })).toHaveLength(3);
    expect(props.onActivate).not.toHaveBeenCalled();
    expect(props.onRestore).not.toHaveBeenCalled();
    expect(props.onRefresh).not.toHaveBeenCalled();
  });

  it("keeps rename drafts when a different row menu opens", () => {
    const props = propsFor([node("root"), node("other")]);
    const view = render(<SearchHistoryDrawer {...props} />);
    fireEvent.click(historyAction("重命名搜索 root"));
    fireEvent.change(screen.getByRole("textbox", { name: "搜索节点名称 root" }), { target: { value: "Unsaved draft" } });
    fireEvent.click(historyAction("重命名搜索 other"));
    expect(screen.getByRole("textbox", { name: "搜索节点名称 root" })).toHaveValue("Unsaved draft");
    view.rerender(<SearchHistoryDrawer {...props} activeId="other" />);
    for (const label of ["root", "other"]) {
      expect(screen.getByRole("textbox", { name: `搜索节点名称 ${label}` })).toBeVisible();
      expect(screen.getByRole("button", { name: `显示记录操作 ${label}` })).toBeVisible();
    }
    fireEvent.keyDown(screen.getByRole("textbox", { name: "搜索节点名称 root" }), { key: "Escape" });
    expect(screen.getByRole("textbox", { name: "搜索节点名称 other" })).toBeVisible();
    expect(props.onUpdate).not.toHaveBeenCalled();
    expect(props.onActivate).not.toHaveBeenCalled();
    expect(props.onRestore).not.toHaveBeenCalled();
    expect(props.onRefresh).not.toHaveBeenCalled();
  });

  it.each(["failed", "retryable"] as const)("shows inactive %s persistence errors and retry without hiding them in actions", (persistence) => {
    const props = propsFor([node("root"), node("other", { persistence, persistenceError: "保存被拒绝" })]);
    render(<SearchHistoryDrawer {...props} />);
    expect(screen.getByLabelText("搜索历史摘要")).toHaveTextContent("1 条待重试");
    expect(screen.getByRole("alert")).toHaveTextContent("保存被拒绝");
    expect(screen.getByLabelText("搜索节点保存状态 other")).toHaveTextContent(persistence === "failed" ? "保存失败，可重试" : "等待重试");
    fireEvent.click(screen.getByRole("button", { name: "重试保存搜索 other" }));
    expect(props.onRetry).toHaveBeenCalledExactlyOnceWith("other");
    expect(props.onActivate).not.toHaveBeenCalled();
    expect(props.onRefresh).not.toHaveBeenCalled();
  });

  it("keeps load failures, reload and unsupported/loading/saving summaries visible", () => {
    const props = propsFor();
    const view = render(<SearchHistoryDrawer {...props} state={{ ...props.state, status: "failed", error: "历史加载失败" }} />);
    expect(screen.getByLabelText("搜索历史摘要")).toHaveTextContent("加载失败");
    expect(screen.getByLabelText("搜索树存储状态")).toHaveTextContent("历史加载失败");
    expect(historyAction("删除搜索分支 root")).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "重试加载搜索树" }));
    expect(props.onReload).toHaveBeenCalledTimes(1);
    view.rerender(<SearchHistoryDrawer {...props} state={{ ...props.state, status: "unsupported" }} />);
    expect(screen.getByLabelText("搜索历史摘要")).toHaveTextContent("本次临时记录");
    view.rerender(<SearchHistoryDrawer {...props} state={{ ...props.state, status: "loading" }} />);
    expect(screen.getByText("正在加载已保存搜索树…")).toBeVisible();
    expect(historyAction("删除搜索分支 root")).toBeDisabled();
    view.rerender(<SearchHistoryDrawer {...props} state={{ ...props.state, nodes: [node("root", { persistence: "saving" })] }} />);
    expect(screen.getByLabelText("搜索历史摘要")).toHaveTextContent("1 条保存中");
    view.rerender(<SearchHistoryDrawer {...props} state={{ ...props.state, error: "磁盘只读" }} />);
    expect(screen.getByLabelText("搜索历史摘要")).toHaveTextContent("存储异常");
    expect(screen.getByLabelText("搜索树存储状态")).toHaveTextContent("磁盘只读");
    expect(props.onRestore).not.toHaveBeenCalled();
    expect(props.onRefresh).not.toHaveBeenCalled();
  });

  it("keeps in-flight search and deletion guards on actions", () => {
    const props = propsFor();
    const view = render(<SearchHistoryDrawer {...props} searching />);
    expect(historyAction("重新执行当前搜索")).toBeDisabled();
    view.rerender(<SearchHistoryDrawer {...props} state={{ ...props.state, nodes: [node("root", { deleting: true })] }} />);
    expect(screen.getByRole("button", { name: "切换搜索 root" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "显示记录操作 root" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "删除搜索分支 root" })).not.toBeInTheDocument();
  });
});

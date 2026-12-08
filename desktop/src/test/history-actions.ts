import { fireEvent, screen, within } from "@testing-library/react";

export function revealHistoryActions(group: HTMLElement): HTMLElement {
  const trigger = within(group).getAllByRole("button")[0];
  if (trigger.getAttribute("aria-expanded") !== "true") fireEvent.click(trigger);
  const panel = document.getElementById(trigger.getAttribute("aria-controls")!);
  return panel?.querySelector<HTMLElement>("button:not(:disabled)") ?? trigger;
}

export function historyAction(name: string) {
  const label = name.match(/^(?:恢复搜索|重新执行搜索|重命名搜索|新栏打开搜索|删除搜索分支) (.+)$/)?.[1];
  const active = name === "重新执行当前搜索" ? screen.queryByRole("treeitem", { selected: true }) : null;
  const group = ["批量删除", "清空记录", "退出多选"].includes(name) ? screen.queryByRole("group", { name: "搜索记录管理操作" }) :
    label ? screen.queryByRole("group", { name: `搜索操作 ${label}` }) : active ? within(active).getAllByRole("group", { name: /^搜索操作 / })[0] : null;
  if (group) revealHistoryActions(group);
  return screen.getByRole("button", { name });
}

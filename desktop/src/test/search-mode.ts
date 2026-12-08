import { fireEvent, screen, within } from "@testing-library/react";

export function chooseSearchMode(mode: "hybrid" | "keyword" | "semantic") {
  const advanced = screen.getByRole("button", { name: "更多筛选" });
  const closed = advanced.getAttribute("aria-expanded") !== "true";
  if (closed) fireEvent.click(advanced);
  const modes = within(screen.getByRole("group", { name: "搜索模式" }));
  fireEvent.click(modes.getByRole("button", { name: { hybrid: "混合", keyword: "关键词", semantic: "CLAP 语义" }[mode] }));
  if (closed) fireEvent.click(advanced);
}

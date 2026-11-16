import { fireEvent, render, within, type RenderOptions } from "@testing-library/react";
import type { ReactNode } from "react";

export function renderWithHistory(ui: ReactNode, options?: RenderOptions) {
  const result = render(ui, options);
  const advanced = within(result.container).queryByText("高级搜索与操作");
  if (advanced && !advanced.closest("details")?.open) fireEvent.click(advanced);
  const toggle = within(result.container).queryByRole("button", { name: "搜索历史 / 搜索树" });
  if (toggle?.getAttribute("aria-expanded") === "false") fireEvent.click(toggle);
  return result;
}

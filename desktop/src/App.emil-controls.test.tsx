import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import App from "./App";
import type { DesktopApi } from "./lib/backend";
import { renderWithHistory } from "./test/render-with-history";
import { emptyOrganization } from "./organization-model";

function setup() {
  const calls: Array<Record<string, unknown>> = [];
  const request = vi.fn(async (method: string, params: Record<string, unknown> = {}) => {
    if (method === "list_workspaces") return { workspaces: [], activeId: null };
    if (method === "search") {
      calls.push(params);
      return { sessionId: `test-${calls.length}`, results: [], total: 0, hasMore: false, elapsedMs: 1 };
    }
    if (method === "jobs") return [];
    if (method === "facets") return { categories: [], history: [] };
    if (method === "organization") return emptyOrganization;
    if (method === "health") return { files: 0, vectors: 0, freeBytes: 0 };
    return {};
  });
  const api = { request, listLibraries: async () => [], inspectSoundSeekerIndex: async () => ({ detected: false, libraries: [] }) } as unknown as DesktopApi;
  return { calls, ...renderWithHistory(<App api={api} />) };
}

describe("workbench appearance controls", () => {
  it("uses one AI switch for hybrid and keyword and keeps pure CLAP in advanced options", async () => {
    const { calls } = setup();
    const toggle = screen.getByRole("switch", { name: "AI 搜索" });
    expect(toggle).toHaveClass("jelly-toggle--compact");
    expect(toggle.textContent).toBe("AI");
    expect(toggle).toHaveAttribute("aria-checked", "true");
    expect(screen.queryByLabelText("高级搜索")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "CLAP 语义" })).not.toBeInTheDocument();
    const submit = async (query: string, mode: string) => {
      fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: query } });
      fireEvent.submit(screen.getByRole("form", { name: "搜索控制" }));
      await waitFor(() => expect(calls.at(-1)).toMatchObject({ query, mode }));
      await waitFor(() => expect(screen.getByRole("button", { name: /^搜索$/ })).toBeEnabled());
    };
    fireEvent.click(toggle, { detail: 0 });
    expect(toggle).toHaveAttribute("aria-checked", "false");
    expect(calls).toHaveLength(0);
    await submit("metal", "keyword");
    fireEvent.click(toggle, { detail: 0 });
    await submit("door", "hybrid");
    const more = screen.getByRole("button", { name: "更多筛选" });
    fireEvent.click(more);
    const modes = within(screen.getByRole("group", { name: "搜索模式" }));
    const clap = modes.getByRole("button", { name: "CLAP 语义" });
    fireEvent.click(clap);
    expect(clap).toHaveAttribute("aria-pressed", "true");
    expect(toggle).toHaveAttribute("aria-checked", "true");
    await submit("wind", "semantic");
    fireEvent.click(toggle, { detail: 0 });
    expect(toggle).toHaveAttribute("aria-checked", "false");
    await submit("wind", "keyword");
  });

  it("switches the saved theme directly without opening a settings popover", () => {
    localStorage.setItem("sfx-desk-appearance", "dark");
    const { unmount } = setup();
    fireEvent.click(screen.getByRole("button", { name: "切换主题" }));
    expect(document.documentElement).toHaveAttribute("data-theme", "light");
    expect(localStorage.getItem("sfx-desk-appearance")).toBe("light");
    expect(localStorage.getItem("theme-reveal")).toBe("light");
    unmount();
    setup();
    expect(document.documentElement).toHaveAttribute("data-theme", "light");
    localStorage.removeItem("sfx-desk-appearance");
    localStorage.removeItem("theme-reveal");
  });
});

import { historyAction } from "./test/history-actions";
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { renderWithHistory as render } from "./test/render-with-history";
import { expect, it, vi } from "vitest";
import type { ComponentProps } from "react";
import type ResultPane from "./ResultPane";
import type { DesktopApi } from "./lib/backend";
import { emptyOrganization } from "./organization-model";
import App from "./App";

const renderCounts = vi.hoisted(() => new Map<string, number>());
vi.mock("./ResultPane", async (importOriginal) => {
  const original = await importOriginal<typeof import("./ResultPane")>();
  const { memo } = await import("react");
  return { default: memo((props: ComponentProps<typeof ResultPane>) => {
    renderCounts.set(props.name, (renderCounts.get(props.name) ?? 0) + 1);
    return <original.default {...props} />;
  }) };
});

it("does not render an inactive result table for every focused-query keystroke", async () => {
  const node = { id: "root", parentId: null, options: { query: "root", mode: "hybrid", sort: "relevance", filters: {} }, title: "root", collapsed: false, offset: 0, total: 1, selectedId: null, scrollTop: 0, createdAt: "2026-09-09", updatedAt: "2026-09-09" };
  const file = { id: 1, libraryId: "library", path: "E:\\fixture.wav", fileName: "fixture.wav", extension: "wav", parentPath: "E:\\", sizeBytes: 12, score: .5 };
  const request = vi.fn(async (method: string) => {
    if (method === "list_workspaces") return { workspaces: [], activeId: null };
    if (method === "search_result_facets") return null;
    if (method === "list_search_nodes") return { version: 1, nodes: [node], activeId: "root", limits: { maxNodes: 32, maxRows: 2000000, maxBytes: 134217728 } };
    if (method === "search") return { sessionId: "live", results: [file], total: 1, hasMore: false, elapsedMs: 1, totalIsExact: true };
    if (method === "organization") return emptyOrganization;
    if (method === "update_search_node") return node;
    if (method === "jobs") return [];
    if (method === "facets") return { categories: [], history: [] };
    return null;
  });
  const api = { request, listLibraries: async () => [], inspectSoundSeekerIndex: async () => ({ detected: false, libraries: [] }), toAssetUrl: (path: string) => path } as unknown as DesktopApi;
  render(<App api={api} />);
  await screen.findByRole("button", { name: "选择 fixture.wav" });
  fireEvent.click(historyAction("新栏打开搜索 root"));
  await waitFor(() => expect(screen.getByRole("button", { name: "聚焦结果栏 root" })).toHaveAttribute("aria-pressed", "true"));
  const initialCount = renderCounts.get("搜索结果");
  for (const query of ["d", "do", "doo", "door"]) fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: query } });
  expect(renderCounts.get("搜索结果")).toBe(initialCount);
  expect(request.mock.calls.filter(([method]) => method === "search")).toHaveLength(1);
});

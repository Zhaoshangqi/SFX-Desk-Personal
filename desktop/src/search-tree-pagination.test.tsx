import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { renderWithHistory as render } from "./test/render-with-history";
import { describe, expect, it, vi } from "vitest";
import App from "./App";
import type { DesktopApi } from "./lib/backend";
import { emptyOrganization } from "./organization-model";

const options = { query: "metal", mode: "keyword", sort: "name", filters: {} };
const descriptor = (id: string, parentId: string | null = null) => ({ id, parentId, options, title: id, collapsed: false, offset: 0, total: 401, selectedId: null, scrollTop: 0, createdAt: "2026-09-08", updatedAt: "2026-09-08" });
const response = (sessionId?: string) => ({ ...(sessionId ? { sessionId } : {}), results: [{ id: 7, libraryId: "synthetic", path: "E:\\synthetic.wav", fileName: "synthetic.wav", parentPath: "E:\\", extension: "wav", sizeBytes: 10, score: .3 }], total: 401, hasMore: true, warning: null, elapsedMs: 1, totalIsExact: true });
function setup(intercept?: (params: Record<string, unknown>) => unknown) {
  const child = descriptor("child", "root");
  const request = vi.fn(async (method: string, params: Record<string, unknown> = {}): Promise<unknown> => {
    if (method === "list_workspaces") return { workspaces: [], activeId: null };
    if (method === "search_result_facets") return null;
    if (method === "list_search_nodes") return { version: 1, nodes: [descriptor("root"), child], activeId: "child", limits: { maxNodes: 32, maxRows: 2000000, maxBytes: 134217728 } };
    if (method === "organization") return emptyOrganization;
    if (method === "jobs") return [];
    if (method === "health") return { files: 0, vectors: 0, freeBytes: 0 };
    if (method === "facets") return { categories: [], history: [] };
    if (method === "update_search_node") {
      Object.assign(child, { ...(params.offset !== undefined ? { offset: params.offset } : {}), ...(params.selected_id !== undefined ? { selectedId: params.selected_id } : {}), ...(params.scroll_top !== undefined ? { scrollTop: params.scroll_top } : {}) });
      return { ...child };
    }
    if (method === "search") return intercept?.(params) ?? response("restored-session");
    throw new Error(`Unexpected pagination RPC: ${method}`);
  });
  const api = { request, listLibraries: async () => [], inspectSoundSeekerIndex: async () => ({ detected: false, libraries: [] }), toAssetUrl: (path: string) => path } as unknown as DesktopApi;
  const view = render(<App api={api} />);
  const searches = () => request.mock.calls.filter(([method]) => method === "search").map(([, params]) => params!);
  return { ...view, request, searches };
}
async function restored() {
  await waitFor(() => expect(screen.getByRole("button", { name: "恢复搜索 child" })).toHaveAttribute("aria-current", "page"));
  await waitFor(() => expect(screen.getByRole("button", { name: "搜索" })).toBeEnabled());
}
async function nextPage() {
  fireEvent.click(screen.getByRole("button", { name: "下一页" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "搜索" })).toBeEnabled());
}

describe("durable tree pagination fast path", () => {
  it("pages an already restored durable child using its live session, while explicit restore still validates the complete saved snapshot", async () => {
    const test = setup();
    await restored();
    await nextPage();
    expect(test.searches()).toEqual([{ tree_node_id: "child", offset: 0, limit: 200 }, { session_id: "restored-session", offset: 200, limit: 200 }]);
    fireEvent.click(screen.getByRole("button", { name: "恢复搜索 child" }));
    await restored();
    expect(test.searches().at(-1)).toEqual({ tree_node_id: "child", offset: 200, limit: 200 });
    expect(test.request.mock.calls.some(([method]) => method === "save_search_node")).toBe(false);
  });
  it("uses a saved ID for paging when no live session was returned, without adding new conditions", async () => {
    const test = setup(() => response());
    await restored(); await nextPage();
    expect(test.searches()).toEqual([{ tree_node_id: "child", offset: 0, limit: 200 }, { tree_node_id: "child", offset: 200, limit: 200 }]);
  });
  it.each(["搜索快照已过期", "catalog metadata read failed"])("does not automatically rerun or widen after a page error: %s", async (message) => {
    const test = setup((params) => params.session_id ? Promise.reject(new Error(message)) : undefined);
    await restored(); await nextPage();
    expect(test.searches()).toEqual([{ tree_node_id: "child", offset: 0, limit: 200 }, { session_id: "restored-session", offset: 200, limit: 200 }]);
    expect(screen.getByRole("alert")).toHaveTextContent(message);
    fireEvent.click(screen.getByRole("button", { name: "恢复原搜索范围" }));
    await restored();
    expect(test.searches().at(-1)).toEqual({ tree_node_id: "child", offset: 0, limit: 200 });
    expect(test.searches().every((params) => params.tree_node_id || params.session_id)).toBe(true);
  });
  it("does not fall back to saved restoration or a new query when a live page is cancelled", async () => {
    const test = setup((params) => params.session_id ? Promise.reject({ code: "request_cancelled", message: "cancelled" }) : undefined);
    await restored(); await nextPage();
    expect(test.searches()).toEqual([{ tree_node_id: "child", offset: 0, limit: 200 }, { session_id: "restored-session", offset: 200, limit: 200 }]);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "恢复原搜索范围" })).not.toBeInTheDocument();
  });
  it("retains full off-page validation on explicit restore despite a cached live session", async () => {
    let restores = 0;
    const test = setup((params) => params.tree_node_id && ++restores > 1 ? Promise.reject(new Error("off-page member changed")) : undefined);
    await restored();
    fireEvent.click(screen.getByRole("button", { name: "恢复搜索 child" }));
    await restored();
    expect(screen.getByRole("alert")).toHaveTextContent("off-page member changed");
    expect(test.searches()).toEqual([{ tree_node_id: "child", offset: 0, limit: 200 }, { tree_node_id: "child", offset: 0, limit: 200 }]);
  });
  it("does not expose stale page recovery after a newer restore has taken ownership", async () => {
    let rejectPage!: (reason: unknown) => void;
    const test = setup((params) => params.session_id ? new Promise((_resolvePage, reject) => { rejectPage = reject; }) : undefined);
    await restored();
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "下一页" })); });
    expect(test.searches().at(-1)).toEqual({ session_id: "restored-session", offset: 200, limit: 200 });
    fireEvent.click(screen.getByRole("button", { name: "恢复搜索 child" }));
    await restored();
    await act(async () => rejectPage(new Error("old page expired")));
    expect(screen.queryByRole("button", { name: "恢复原搜索范围" })).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(test.searches().at(-1)).toEqual({ tree_node_id: "child", offset: 0, limit: 200 });
  });
});

import { historyAction } from "./test/history-actions";
import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { renderWithHistory as render } from "./test/render-with-history";
import { describe, expect, it, vi } from "vitest";
import App from "./App";
import type { DesktopApi } from "./lib/backend";
import { emptyOrganization, type SearchOptions } from "./organization-model";

const options = { query: "metal", mode: "keyword", sort: "name", filters: {} };
const descriptor = (id: string, parentId: string | null = null) => ({ id, parentId, options, title: id, collapsed: false, offset: 0, total: 401, selectedId: null, scrollTop: 0, createdAt: "2026-09-08", updatedAt: "2026-09-08" });
const response = (sessionId?: string) => ({ ...(sessionId ? { sessionId } : {}), results: [{ id: 7, libraryId: "synthetic", path: "E:\\synthetic.wav", fileName: "synthetic.wav", parentPath: "E:\\", extension: "wav", sizeBytes: 10, score: .3 }], total: 401, hasMore: true, warning: null, elapsedMs: 1, totalIsExact: true });
function setup(intercept?: (params: Record<string, unknown>) => unknown, executed?: SearchOptions) {
  const child = { ...descriptor("child", "root"), ...(executed ? { options: executed } : {}) };
  const request = vi.fn(async (method: string, params: Record<string, unknown> = {}): Promise<unknown> => {
    if (method === "list_workspaces") return { workspaces: [], activeId: null };
    if (method === "search_result_facets") return null;
    if (method === "list_search_nodes") return { version: 1, nodes: [descriptor("root"), child], activeId: "child", limits: { maxNodes: 32, maxRows: 2000000, maxBytes: 134217728 } };
    if (method === "organization") return emptyOrganization;
    if (method === "jobs") return [];
    if (method === "health") return { files: 0, vectors: 0, freeBytes: 0 };
    if (method === "facets") return { categories: [], history: [] };
    if (method === "save_search_node") throw new Error("搜索树容量已满");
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
  await waitFor(() => expect(historyAction("恢复搜索 child")).toHaveAttribute("aria-current", "page"));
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
    fireEvent.click(historyAction("恢复搜索 child"));
    await restored();
    expect(test.searches().at(-1)).toEqual({ tree_node_id: "child", offset: 200, limit: 200 });
    expect(test.request.mock.calls.some(([method]) => method === "save_search_node")).toBe(false);
  });
  it("uses a saved ID for paging when no live session was returned, without adding new conditions", async () => {
    const test = setup(() => response());
    await restored(); await nextPage();
    expect(test.searches()).toEqual([{ tree_node_id: "child", offset: 0, limit: 200 }, { tree_node_id: "child", offset: 200, limit: 200 }]);
  });
  it("retries a missing live page once from its original saved child at the requested offset", async () => {
    const test = setup((params) => params.session_id === "restored-session"
      ? Promise.reject({ code: "search_snapshot_unavailable", message: "搜索结果快照已过期" })
      : response(params.offset === 200 ? "recovered-session" : "restored-session"));
    await restored(); await nextPage();
    expect(test.searches()).toEqual([
      { tree_node_id: "child", offset: 0, limit: 200 },
      { session_id: "restored-session", offset: 200, limit: 200 },
      { tree_node_id: "child", offset: 200, limit: 200 },
    ]);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    await nextPage();
    expect(test.searches().at(-1)).toEqual({ session_id: "recovered-session", offset: 400, limit: 200 });
  });
  it("keeps the old results if recovery cannot validate the saved node", async () => {
    const test = setup((params) => params.session_id
      ? Promise.reject(new Error("搜索结果快照已过期或服务已重启，请取消结果内搜索后重新搜索；未扩大搜索范围"))
      : params.offset === 200 ? Promise.reject(new Error("原素材已变化")) : undefined);
    await restored(); await nextPage();
    expect(test.searches().at(-1)).toEqual({ tree_node_id: "child", offset: 200, limit: 200 });
    expect(screen.getByRole("alert")).toHaveTextContent("原素材已变化");
    expect(screen.getByRole("button", { name: "选择 synthetic.wav" })).toBeVisible();
    expect(test.searches().every((params) => params.tree_node_id || params.session_id)).toBe(true);
  });
  it("retries the requested page from the saved node and leaves the open page visible if it fails again", async () => {
    const test = setup((params) => params.session_id
      ? Promise.reject({ code: "search_snapshot_unavailable", message: "快照不可用" })
      : params.offset === 200 ? Promise.reject(new Error("原素材已变化")) : undefined);
    await restored(); await nextPage();
    fireEvent.click(screen.getByRole("button", { name: "恢复原搜索范围" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "搜索" })).toBeEnabled());
    expect(test.searches().at(-1)).toEqual({ tree_node_id: "child", offset: 200, limit: 200 });
    expect(screen.getByRole("alert")).toHaveTextContent("原素材已变化");
    expect(screen.getByRole("button", { name: "选择 synthetic.wav" })).toBeVisible();
  });
  it("keeps an unsaved page visible and only reruns the executed conditions on explicit recovery", async () => {
    const first = response("temporary");
    const test = setup((params) => {
      if (params.session_id === "temporary") return Promise.reject({ code: "search_snapshot_unavailable", message: "快照不可用" });
      if (params.query === "drum type:wav") return { ...first, results: [{ ...first.results[0], id: 10, fileName: "drum.wav" }] };
    });
    await restored();
    fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: "drum type:wav" } });
    fireEvent.click(screen.getByRole("button", { name: "搜索" }));
    const row = await screen.findByRole("button", { name: "选择 drum.wav" });
    await waitFor(() => expect(screen.getByRole("button", { name: "搜索" })).toBeEnabled());
    fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: "unsubmitted edit" } });
    await nextPage();
    expect(test.searches().at(-1)).toEqual({ session_id: "temporary", offset: 200, limit: 200 });
    expect(row).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "按原条件重搜" }));
    await waitFor(() => expect(test.searches().at(-1)).toMatchObject({ query: "drum type:wav", offset: 0 }));
    expect(test.searches().filter(({ query }) => query === "drum type:wav")).toHaveLength(2);
  });
  it("keeps a refined page when retrying the original query cannot recover its parent scope", async () => {
    const refined = response("refined-session");
    let refinements = 0;
    const test = setup((params) => {
      if (params.session_id === "refined-session") return Promise.reject({ code: "search_snapshot_unavailable", message: "快照不可用" });
      if (params.query === "rusty") {
        if (++refinements > 1) return Promise.reject(new Error("父搜索快照不可用，不能扩大搜索范围"));
        return { ...refined, withinResults: true, results: [{ ...refined.results[0], id: 11, fileName: "rusty.wav" }] };
      }
    });
    await restored();
    fireEvent.change(screen.getByRole("searchbox", { name: "结果内搜索" }), { target: { value: "rusty" } });
    fireEvent.click(screen.getByRole("button", { name: "搜索当前结果" }));
    const row = await screen.findByRole("button", { name: "选择 rusty.wav" });
    await waitFor(() => expect(screen.getByRole("button", { name: "搜索" })).toBeEnabled());
    await nextPage();
    expect(refinements).toBe(1);
    fireEvent.click(screen.getByRole("button", { name: "按原条件重搜" }));
    expect(await screen.findByText("父搜索快照不可用，不能扩大搜索范围")).toHaveAttribute("role", "alert");
    expect(row).toBeVisible();
    expect(test.searches().filter(({ query }) => query === "rusty")).toHaveLength(2);
    expect(test.searches().filter(({ query }) => query === "rusty").every((params) => params.within_tree_node_id === "child")).toBe(true);
  });
  it.each(["catalog metadata read failed"])("does not automatically rerun or widen after a page error: %s", async (message) => {
    const test = setup((params) => params.session_id ? Promise.reject(new Error(message)) : undefined);
    await restored(); await nextPage();
    expect(test.searches()).toEqual([{ tree_node_id: "child", offset: 0, limit: 200 }, { session_id: "restored-session", offset: 200, limit: 200 }]);
    expect(screen.getByRole("alert")).toHaveTextContent(message);
    fireEvent.click(screen.getByRole("button", { name: "恢复原搜索范围" }));
    await restored();
    expect(test.searches().at(-1)).toEqual({ tree_node_id: "child", offset: 200, limit: 200 });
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
    fireEvent.click(historyAction("恢复搜索 child"));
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
    fireEvent.click(historyAction("恢复搜索 child"));
    await restored();
    await act(async () => rejectPage(new Error("old page expired")));
    expect(screen.queryByRole("button", { name: "恢复原搜索范围" })).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(test.searches().at(-1)).toEqual({ tree_node_id: "child", offset: 0, limit: 200 });
  });
});

describe("result limits", () => {
  const executed: SearchOptions = { query: "metal", mode: "hybrid", sort: "name", filters: { extension: "wav" }, retrievalPolicy: { version: 1, mode: "focused" } };
  const limited = (before: number) => ({ ...response("limited"), total: 2000, withinResults: true,
    retrieval: { requestedMode: "focused", resultLimit: 2000, matchedBeforeLimit: before } });
  it("distinguishes a true cap and expands only the executed query in the same parent", async () => {
    const test = setup((params) => params.tree_node_id ? limited(2450) : { ...response("full"), total: 2450, withinResults: true }, executed);
    await restored();
    expect(screen.getByRole("status", { name: "结果条数限制" })).toHaveTextContent(/2,450.*2,000/);
    fireEvent.change(screen.getByRole("searchbox", { name: "搜索音效" }), { target: { value: "unsubmitted edit" } });
    fireEvent.click(screen.getByRole("button", { name: "查看全部筛选结果" }));
    await waitFor(() => expect(test.searches().at(-1)).toMatchObject({
      query: "metal", filters: { extension: "wav" }, sort: "name", within_tree_node_id: "root", retrieval_policy: { version: 1, mode: "auto" },
    }));
    expect(test.searches().at(-1)).not.toHaveProperty("within_session");
    await waitFor(() => expect(screen.queryByRole("status", { name: "结果条数限制" })).not.toBeInTheDocument());
  });
  it("does not claim truncation when exactly 2,000 rows matched", async () => {
    setup(() => limited(2000), executed);
    await restored();
    expect(screen.queryByRole("status", { name: "结果条数限制" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "查看全部筛选结果" })).not.toBeInTheDocument();
  });
});

describe("continuous results", () => {
  const batch = (offset: number) => ({ ...response("continuous"), total: 401, hasMore: offset < 400,
    results: Array.from({ length: Math.min(200, 401 - offset) }, (_, index) => {
      const id = offset + index + 1;
      return { ...response().results[0], id, path: `E:/fixture/hit-${id}.wav`, fileName: `hit-${id}.wav` };
    }),
  });
  it("loads the next batch near the edge without replacing the selection, checked rows, or scrolling back", { timeout: 20_000 }, async () => {
    const test = setup((params) => batch(Number(params.offset ?? 0)));
    await restored();
    const list = screen.getByRole("list", { name: "结果内容 搜索结果" });
    const selected = screen.getByRole("button", { name: "选择 hit-1.wav" });
    fireEvent.click(selected);
    fireEvent.click(screen.getByRole("checkbox", { name: "勾选 hit-1.wav" }));
    Object.defineProperties(list, { clientHeight: { value: 400 }, scrollHeight: { value: 6450, configurable: true } });
    for (const position of [6090, 6099, 6100]) fireEvent.scroll(list, { target: { scrollTop: position } });
    await screen.findByRole("button", { name: "选择 hit-201.wav" });
    expect(test.searches().slice(1)).toEqual([{ session_id: "continuous", offset: 200, limit: 200 }]);
    expect(selected).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("checkbox", { name: "勾选 hit-1.wav" })).toBeChecked();
    expect(list.scrollTop).toBe(6100);

    Object.defineProperty(list, "scrollHeight", { value: 12850, configurable: true });
    fireEvent.scroll(list, { target: { scrollTop: 6500 } });
    await waitFor(() => expect(test.request).toHaveBeenCalledWith("update_search_node", expect.objectContaining({
      offset: 200, scroll_top: 100,
    })));
  });
  it("retries scroll loading after explicitly restoring the same saved result", async () => {
    let pageAttempts = 0;
    const test = setup((params) => {
      const snapshot = response("same-session");
      if (params.offset === 1) {
        if (++pageAttempts === 1) throw new Error("页读取失败");
        return { ...snapshot, results: [{ ...snapshot.results[0], id: 8, fileName: "next.wav" }] };
      }
      return snapshot;
    });
    await restored();
    const list = screen.getByRole("list", { name: "结果内容 搜索结果" });
    Object.defineProperties(list, { clientHeight: { value: 220 }, scrollHeight: { value: 250 } });
    fireEvent.scroll(list, { target: { scrollTop: 30 } });
    fireEvent.click(await screen.findByRole("button", { name: "恢复原搜索范围" }));
    await restored();
    fireEvent.scroll(list, { target: { scrollTop: 29 } });
    expect(await screen.findByRole("button", { name: "选择 next.wav" })).toBeVisible();
    expect(test.searches().filter(({ offset }) => offset === 1)).toHaveLength(2);
  });
});

import { act, renderHook, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { useWorkspaceFacets } from "./workspace-facets";
import type { DesktopApi } from "./lib/backend";

const all = { categories: [{ catid: "AIR", category: "AIR", subcategory: "", count: 20 }], history: [] };

it("scopes complete sidebar counts and does not treat an empty group as all libraries", async () => {
  const request = vi.fn().mockResolvedValue({ categories: [], history: [] });
  const api = { request } as unknown as DesktopApi;
  const { result } = renderHook(() => useWorkspaceFacets(api, all, [], true));
  await waitFor(() => expect(request).toHaveBeenCalledWith("facets", { filters: { libraryIds: [] } }));
  expect(result.current.facets.categories).toEqual([]);
  expect(result.current.error).toBeNull();
});

it("does not request group facets for all libraries or when the workspace is unreadable", () => {
  const request = vi.fn();
  const api = { request } as unknown as DesktopApi;
  const { result, rerender } = renderHook(({ ready }) => useWorkspaceFacets(api, all, undefined, ready), { initialProps: { ready: true } });
  expect(result.current.facets).toEqual(all);
  rerender({ ready: false });
  expect(result.current.facets.categories).toEqual([]);
  expect(request).not.toHaveBeenCalled();
});

it("ignores stale group counts and refreshes after catalog classification changes", async () => {
  let finish: (value: unknown) => void = () => {};
  const request = vi.fn().mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; })).mockResolvedValue({ categories: [], history: [] });
  const api = { request } as unknown as DesktopApi;
  const { result, rerender } = renderHook(({ ids, catalog }) => useWorkspaceFacets(api, catalog, ids, true), { initialProps: { ids: ["old"], catalog: all } });
  await waitFor(() => expect(request).toHaveBeenCalledTimes(1));
  rerender({ ids: ["new"], catalog: all });
  await waitFor(() => expect(request).toHaveBeenCalledTimes(2));
  await act(async () => { finish(all); });
  expect(result.current.facets.categories).toEqual([]);
  rerender({ ids: ["new"], catalog: { ...all } });
  await waitFor(() => expect(request).toHaveBeenCalledTimes(3));
});

it("reports scoped facet failure without substituting misleading global counts", async () => {
  const request = vi.fn().mockRejectedValue(new Error("library missing"));
  const api = { request } as unknown as DesktopApi;
  const { result } = renderHook(() => useWorkspaceFacets(api, all, ["missing"], true));
  await waitFor(() => expect(result.current.error).toContain("library missing"));
  expect(result.current.facets.categories).toEqual([]);
});

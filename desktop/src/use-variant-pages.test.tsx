import { act, renderHook, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import type { DesktopApi } from "./lib/backend";
import { useVariantPages } from "./use-variant-pages";

const entry = (id: number) => ({ file: { id, fileName: id + ".wav" }, variantCount: 1 });
const apiFor = (request: unknown) => ({ request } as DesktopApi);

it("paginates group representatives independently from raw offsets and retries a failed second page", async () => {
  let failed = false;
  const request = vi.fn(async (_, p) => {
    if (p.offset && !failed) { failed = true; throw Error("offline"); }
    return { offset: p.offset, sourceTotal: 500, total: 202, results: Array.from({length:p.offset ? 2 : 200}, (_,i) => entry(i + 1 + p.offset)) };
  });
  const api = apiFor(request);
  const { result } = renderHook(() => useVariantPages(api, "saved-node", true, 500));
  await waitFor(() => expect(result.current.entries).toHaveLength(200));
  act(() => result.current.next());
  await waitFor(() => expect(result.current.error).toContain("offline"));
  expect(result.current.entries).toHaveLength(200);
  act(() => result.current.retry());
  await waitFor(() => expect(result.current.entries).toHaveLength(202));
  expect(result.current.entries.at(-1)?.file.id).toBe(202);
  expect(result.current.more).toBe(false);
  expect(request).toHaveBeenLastCalledWith("similarity_variants", {tree_node_id:"saved-node", offset:200, limit:200});
});

it("drops a delayed group reply after changing snapshots, and rejects inconsistent pages", async () => {
  let finish!: (data: unknown) => void;
  const api = apiFor((_: string, p: {session_id:string}) => p.session_id === "old" ? new Promise(resolve => { finish = resolve; }) :
    Promise.resolve({ offset: 0, sourceTotal: 999, total: 1, results:[entry(2)] }));
  const { result, rerender } = renderHook(({ token }) => useVariantPages(api, token, false, 1, 40), {initialProps:{token:"old"}});
  rerender({token:"new"});
  await waitFor(() => expect(result.current.error).toContain("不一致"));
  await act(async () => finish({offset:0, sourceTotal:1, total:1, results:[entry(1)]}));
  expect(result.current.entries).toHaveLength(0);
});

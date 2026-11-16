import { act, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useProgressiveSearch } from "./progressive-search";
import type { DesktopApi } from "./lib/backend";

const snapshot = { version: 1, state: "provisional", revision: 1, stage: "ranked", results: [], approximate: false, total: null };
afterEach(() => vi.useRealTimers());

it.each(["api", "owner", "workspace"])("invalidates the %s lifetime without clearing a newer search", async (field) => {
  vi.useFakeTimers();
  const replies: ((value: unknown) => void)[] = [];
  const request = vi.fn(() => new Promise((resolve) => replies.push(resolve)));
  const props = { api: { request } as unknown as DesktopApi, owner: {}, workspace: "all" };
  const hook = renderHook(({ api, owner, workspace }) => useProgressiveSearch(api, owner, workspace), { initialProps: props });
  let finishOld!: () => void;
  act(() => { finishOld = hook.result.current.start("old", () => true); });
  await act(async () => { await vi.advanceTimersByTimeAsync(250); replies[0](snapshot); });
  expect(hook.result.current.preview).toEqual(snapshot);
  await act(async () => { await vi.advanceTimersByTimeAsync(250); });
  const next = { ...props, [field]: field === "api" ? { request } : field === "owner" ? {} : "new" };
  hook.rerender(next);
  expect(hook.result.current.preview).toBeNull();
  act(() => { hook.result.current.start("new", () => true); });
  await act(async () => { await vi.advanceTimersByTimeAsync(250); replies[2](snapshot); });
  act(() => finishOld());
  await act(async () => { replies[1]({ ...snapshot, revision: 9 }); });
  expect(hook.result.current.preview?.revision).toBe(1);
  hook.unmount();
  await vi.advanceTimersByTimeAsync(1000);
  expect(request).toHaveBeenCalledTimes(3);
});

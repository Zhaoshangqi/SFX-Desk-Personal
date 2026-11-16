import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { previewVolumeKey, usePreviewVolume } from "./use-preview-volume";

afterEach(() => { cleanup(); vi.restoreAllMocks(); localStorage.clear(); });

it.each([.37, 0, 1])("restores volume %s after the application remounts", (value) => {
  const first = renderHook(usePreviewVolume);
  act(() => first.result.current[1](value)); first.unmount();
  const next = renderHook(usePreviewVolume);
  expect(next.result.current[0]).toBe(value);
});

it.each(["", " ", "null", "NaN", "Infinity", "-1", "1.5", "no"])('rejects invalid saved volume "%s"', (raw) => {
  localStorage.setItem(previewVolumeKey, raw);
  expect(renderHook(usePreviewVolume).result.current[0]).toBe(1);
});

it("keeps session volume working when persistent storage is unavailable", () => {
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new Error("denied"); });
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("full"); });
  const state = renderHook(usePreviewVolume);
  act(() => state.result.current[1](.22)); expect(state.result.current[0]).toBe(.22);
  act(() => state.result.current[1](NaN)); expect(state.result.current[0]).toBe(.22);
});

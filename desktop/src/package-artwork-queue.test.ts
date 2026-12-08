import { afterEach, expect, it, vi } from "vitest";
import type { AudioFileRecord } from "./contracts";
import type { DesktopApi } from "./lib/backend";
import { createPackageArtworkQueue } from "./package-artwork-queue";

const file = (id: number, libraryId = "lib"): AudioFileRecord => ({
  id, libraryId, parentPath: "E:\\Archive\\Pack\\WAV", path: `E:\\Archive\\Pack\\WAV\\${id}.wav`,
  fileName: `${id}.wav`, extension: "wav", sizeBytes: 100, score: null,
});
const art = { packageId: "one", packageName: "Pack", libraryId: "lib", pathPrefix: "E:\\Archive\\Pack", src: "data:image/png;base64,cGlj" };
const response = (files: number[]) => ({
  byFile: Object.fromEntries(files.map((id) => [id, art.packageId])), covers: { [art.packageId]: art },
});

afterEach(() => vi.useRealTimers());

it("coalesces visible rows into one thumbnail request and reuses one package object", async () => {
  vi.useFakeTimers();
  const request = vi.fn(async () => response([1, 2]));
  const store = createPackageArtworkQueue({ request } as unknown as DesktopApi, { delay: 10 });
  const one = vi.fn(), two = vi.fn();
  store.subscribe(file(1), one);
  store.subscribe(file(2), two);
  await vi.advanceTimersByTimeAsync(11);
  expect(request).toHaveBeenCalledExactlyOnceWith("package_covers", { file_ids: [1, 2], thumbnail: true });
  expect(one.mock.lastCall?.[0]).toEqual(art);
  expect(one.mock.lastCall?.[0]).toBe(two.mock.lastCall?.[0]);
  expect(store.get(file(2))).toBe(one.mock.lastCall?.[0]);
  expect(store.get(file(2, "different"))).toBeNull();
});

it("does not publish late results after every visible subscriber leaves", async () => {
  vi.useFakeTimers();
  let answer!: (value: ReturnType<typeof response>) => void;
  const cancel = vi.fn(async () => undefined);
  const scheduledRequest = vi.fn(() => Object.assign(new Promise((resolve) => { answer = resolve; }), { cancel }));
  const store = createPackageArtworkQueue({ scheduledRequest } as unknown as DesktopApi, { delay: 10 });
  const listener = vi.fn();
  const leave = store.subscribe(file(1), listener);
  await vi.advanceTimersByTimeAsync(11);
  expect(scheduledRequest).toHaveBeenCalledTimes(1);
  leave();
  expect(cancel).toHaveBeenCalledTimes(1);
  answer(response([1]));
  await vi.advanceTimersByTimeAsync(11);
  expect(listener).toHaveBeenCalledExactlyOnceWith(null);
  expect(store.get(file(1))).toBeNull();
});

it("rejects mismatched package scope even for valid image data", async () => {
  vi.useFakeTimers();
  const request = vi.fn(async () => ({ byFile: { "1": "one" }, covers: { one: { ...art, pathPrefix: "E:\\Archive\\Pack-two" } } }));
  const store = createPackageArtworkQueue({ request } as unknown as DesktopApi, { delay: 10 });
  const listener = vi.fn();
  store.subscribe(file(1), listener);
  await vi.advanceTimersByTimeAsync(11);
  expect(listener).not.toHaveBeenCalledWith(expect.objectContaining({ packageId: "one" }));
  expect(store.get(file(1))).toBeNull();
});

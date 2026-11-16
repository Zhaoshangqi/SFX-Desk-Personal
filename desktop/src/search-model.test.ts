import { describe, expect, it, vi } from "vitest";
import { batchQueries, executeBatch, mergeRestoredOptions, searchKey, snapshotRequest } from "./search-model";

const options = { query: "metal door", mode: "hybrid", sort: "relevance", filters: { libraryId: "library" } };

describe("search workflow contracts", () => {
  it("restores conditions while preserving draft edits made during the request", () => {
    const target = { ...options, query: "", mode: "audio", referenceId: 7, sort: "name" };
    expect(mergeRestoredOptions(target, options, { ...options, query: "wind", mode: "keyword" })).toMatchObject({ query: "wind", mode: "keyword", sort: "name", referenceId: undefined });
    expect(mergeRestoredOptions(target, options, { ...options, sort: "duration" })).toMatchObject({ mode: "audio", referenceId: 7, sort: "duration" });
  });
  it("does not restore an old directory after a library change during loading", () => {
    const target = { ...options, filters: { libraryId: "old", pathPrefix: "E:\\old" } };
    const result = mergeRestoredOptions(target, options, { ...options, filters: { libraryId: "new" } });
    expect(result.filters).toEqual({ libraryId: "new" });
  });
  it("reuses equivalent options but never a different parent scope", () => {
    expect(searchKey(options, null)).toBe(searchKey({ ...options, filters: { favorite: false, ucs: "", libraryId: "library" } }, null));
    expect(searchKey(options, "parent")).not.toBe(searchKey(options, null));
    expect(searchKey({ ...options, sort: "name" }, null)).not.toBe(searchKey(options, null));
  });
  it("restores by snapshot only without submitting query or narrowing to one page", () => {
    expect(snapshotRequest("snapshot", 400)).toEqual({ session_id: "snapshot", offset: 400, limit: 200 });
    expect(() => snapshotRequest("", 0)).toThrow(/快照/);
  });
  it("preserves nonempty query order and rejects an oversized batch before submission", () => {
    expect(batchQueries(" door \r\n\n wind\n door ")).toEqual(["door", "wind", "door"]);
    expect(() => batchQueries(" ")).toThrow();
    expect(() => batchQueries("a".repeat(1025))).toThrow();
    expect(() => batchQueries(Array(101).fill("door").join("\n"))).toThrow();
  });
  it("executes sequentially, retaining individual failures", async () => {
    const states: string[] = [];
    let active = 0;
    const execute = vi.fn(async (query: string) => {
      expect(active++).toBe(0);
      await Promise.resolve();
      active--;
      if (query === "bad") throw new Error("failure");
    });
    await executeBatch(["door", "bad", "wind"], execute, () => false, (index, status) => states.push(`${index}:${status}`));
    expect(execute.mock.calls.flat()).toEqual(["door", "bad", "wind"]);
    expect(states).toEqual(["0:running", "0:completed", "1:running", "1:failed", "2:running", "2:completed"]);
  });
  it("discards the active result after stop without submitting any later queries", async () => {
    let stopped = false;
    const execute = vi.fn(async () => { stopped = true; });
    const report = vi.fn();
    await executeBatch(["door", "wind", "rain"], execute, () => stopped, report);
    expect(execute).toHaveBeenCalledTimes(1);
    expect(report.mock.calls.map(([index, status]) => [index, status])).toEqual([[0, "running"], [0, "cancelled"], [1, "cancelled"], [2, "cancelled"]]);
  });
  it("recognizes cancellation by code and stops the rest of a batch", async () => {
    const execute = vi.fn().mockRejectedValue({ code: "request_cancelled", message: "localized reason" });
    const report = vi.fn();
    await executeBatch(["door", "wind"], execute, () => false, report);
    expect(execute).toHaveBeenCalledTimes(1);
    expect(report.mock.calls).toEqual([[0, "running"], [0, "cancelled"], [1, "cancelled"]]);
  });
  it("does not classify a message containing request_cancelled as cancellation", async () => {
    const execute = vi.fn().mockRejectedValueOnce(new Error("request_cancelled is not a code")).mockResolvedValue(undefined);
    const report = vi.fn();
    await executeBatch(["door", "wind"], execute, () => false, report);
    expect(execute).toHaveBeenCalledTimes(2);
    expect(report).toHaveBeenCalledWith(0, "failed", "request_cancelled is not a code");
  });
});

import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { createAppColumns } from "./app-result-columns";
import { createResultScrollQueue } from "./result-scroll";

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());
function setup() {
  const columns = createAppColumns();
  const handle = columns.focused();
  handle.runtime.activeNode.current = "root";
  let lifetime: object | null = {};
  const persist = vi.fn();
  const queue = createResultScrollQueue(columns, () => {
    const captured = lifetime;
    return () => captured !== null && captured === lifetime;
  }, persist);
  const notified = vi.fn();
  columns.subscribe(notified);
  return { columns, handle, persist, notified, queue, expire: () => { lifetime = null; } };
}

it.each(["request", "node", "page", "snapshot", "column", "api"])("rejects a queued position after its %s generation changes", (change) => {
  const test = setup();
  test.queue.schedule(test.handle, 97);
  if (change === "request") test.handle.runtime.searchSequence.current++;
  if (change === "node") test.handle.runtime.activeNode.current = "other";
  if (change === "page") test.columns.setView(test.handle, (view) => ({ ...view, pageOffset: 200 }));
  if (change === "snapshot") test.columns.setView(test.handle, (view) => ({ ...view, searchInfo: { sessionId: "new", results: [], total: 0, hasMore: false, elapsedMs: 1, warning: null, totalIsExact: true } }));
  if (change === "column") test.columns.close(test.handle);
  if (change === "api") test.expire();
  const before = test.notified.mock.calls.length;
  vi.advanceTimersByTime(1000);
  expect(test.notified).toHaveBeenCalledTimes(before);
  expect(test.persist).not.toHaveBeenCalled();
  expect(test.columns.focused().view.scrollTop).toBe(0);
});

it("does not starve the last position under continuous events", () => {
  const test = setup();
  for (let position = 1; position <= 20; position++) {
    test.queue.schedule(test.handle, position);
    vi.advanceTimersByTime(30);
  }
  expect(test.notified).toHaveBeenCalledTimes(4);
  expect(test.persist).toHaveBeenCalledTimes(4);
  expect(test.persist).toHaveBeenLastCalledWith("root", { offset: 0, scroll_top: 20, selected_id: null });
  expect(test.columns.focused().view.scrollTop).toBe(20);
  expect(vi.getTimerCount()).toBe(0);
});

it("retains background local positions without replacing the focused node cursor", () => {
  const test = setup();
  const other = test.columns.open({ name: "other" });
  other.runtime.activeNode.current = "root";
  test.queue.schedule(test.handle, 97);
  vi.advanceTimersByTime(150);
  expect(test.columns.get(test.handle)!.view.scrollTop).toBe(97);
  expect(test.columns.focused().view.scrollTop).toBe(0);
  expect(test.persist).not.toHaveBeenCalled();
});

it("keeps the pending position across unrelated view updates", () => {
  const test = setup();
  test.queue.schedule(test.handle, 97);
  test.columns.setView(test.handle, (view) => ({ ...view, query: "draft", results: [...view.results] }));
  vi.advanceTimersByTime(150);
  expect(test.columns.focused().view).toMatchObject({ query: "draft", scrollTop: 97 });
  expect(test.persist).toHaveBeenCalledExactlyOnceWith("root", { offset: 0, scroll_top: 97, selected_id: null });
});

it("flushes and clears all timers before invalidation without replaying callbacks", () => {
  const test = setup();
  test.queue.schedule(test.handle, 97);
  test.queue.flush();
  test.expire();
  const before = test.notified.mock.calls.length;
  vi.advanceTimersByTime(1000);
  expect(test.notified).toHaveBeenCalledTimes(before);
  expect(test.persist).toHaveBeenCalledExactlyOnceWith("root", { offset: 0, scroll_top: 97, selected_id: null });
  expect(vi.getTimerCount()).toBe(0);
});

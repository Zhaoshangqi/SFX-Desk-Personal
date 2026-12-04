import type { AppColumns, ResultView } from "./app-result-columns";
import type { ResultColumnHandle } from "./result-columns";

export const RESULT_BATCH_SIZE = 200;
export const RESULT_ROW_HEIGHT = 32;

export function resultHistoryPosition(view: Pick<ResultView, "pageOffset" | "results" | "selected">, scrollTop: number) {
  const batchHeight = RESULT_BATCH_SIZE * RESULT_ROW_HEIGHT;
  const batch = Math.min(Math.floor(Math.max(0, scrollTop) / batchHeight), Math.max(0, Math.ceil(view.results.length / RESULT_BATCH_SIZE) - 1));
  const start = batch * RESULT_BATCH_SIZE;
  const selected = view.selected?.id ?? null;
  const selectedInBatch = view.results.length <= RESULT_BATCH_SIZE || view.results.slice(start, start + RESULT_BATCH_SIZE).some((row) => row.id === selected);
  return { offset: view.pageOffset + start, scroll_top: scrollTop - batch * batchHeight, selected_id: selectedInBatch ? selected : null };
}

export function createResultScrollQueue(columns: AppColumns, captureLifetime: () => () => boolean, persist: (nodeId: string, position: ReturnType<typeof resultHistoryPosition>) => void) {
  const pending = new Map<object, { timer: ReturnType<typeof setTimeout>; commit: () => void }>();
  const flush = (handle?: ResultColumnHandle) => {
    for (const epoch of handle ? [handle.epoch] : [...pending.keys()]) {
      const entry = pending.get(epoch);
      if (!entry) continue;
      clearTimeout(entry.timer);
      pending.delete(epoch);
      entry.commit();
    }
  };
  return {
    flush,
    schedule(handle: ResultColumnHandle, scrollTop: number) {
      const column = columns.get(handle);
      const ownsLifetime = captureLifetime();
      if (!column || !ownsLifetime()) return;
      const existing = pending.get(handle.epoch);
      if (!existing && column.view.scrollTop === scrollTop) return;
      const nodeId = column.runtime.activeNode.current;
      const sequence = column.runtime.searchSequence.current;
      const pageOffset = column.view.pageOffset;
      const searchInfo = column.view.searchInfo;
      const commit = () => {
        const current = columns.get(handle);
        if (!ownsLifetime() || !current || current.runtime.searchSequence.current !== sequence || current.runtime.activeNode.current !== nodeId || current.view.pageOffset !== pageOffset || current.view.searchInfo !== searchInfo) return;
        if (current.view.scrollTop === scrollTop) return;
        columns.setView(handle, (view) => ({ ...view, scrollTop }));
        if (nodeId && columns.focused().epoch === handle.epoch) persist(nodeId, resultHistoryPosition(current.view, scrollTop));
      };
      if (existing) existing.commit = commit;
      else pending.set(handle.epoch, { timer: setTimeout(() => flush(handle), 150), commit });
    },
  };
}

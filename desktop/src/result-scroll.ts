import type { AppColumns } from "./app-result-columns";
import type { ResultColumnHandle } from "./result-columns";

export function createResultScrollQueue(columns: AppColumns, captureLifetime: () => () => boolean, persist: (nodeId: string, scrollTop: number) => void) {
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
        if (nodeId && columns.focused().epoch === handle.epoch) persist(nodeId, scrollTop);
      };
      if (existing) existing.commit = commit;
      else pending.set(handle.epoch, { timer: setTimeout(() => flush(handle), 150), commit });
    },
  };
}

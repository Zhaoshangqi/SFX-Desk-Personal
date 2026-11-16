import type { AudioFileRecord } from "./contracts";
import type { DesktopApi } from "./lib/backend";
import type { LibraryScopeState } from "./library-scope";
import { workspaceFilters } from "./library-scope";

export interface StartupCatalogPreview {
  results: AudioFileRecord[];
  total: number;
  workspaceSettings: string | null;
}

export function requestStartupPreview(api: DesktopApi, workspace: LibraryScopeState | Promise<LibraryScopeState>, owns: () => boolean, apply: (rows: AudioFileRecord[]) => void) {
  const reading = Promise.resolve().then(() => owns() ? api.startupCatalog?.() ?? null : null);
  void Promise.all([reading, workspace]).then(([cache, currentWorkspace]) => {
    if (!cache || !owns() || !Array.isArray(cache.results) || cache.results.length > 200
      || !Number.isSafeInteger(cache.total) || cache.total < cache.results.length) return;
    const saved: LibraryScopeState = cache.workspaceSettings === null ? { activeId: null, workspaces: [] } : JSON.parse(cache.workspaceSettings);
    if (saved.activeId !== currentWorkspace.activeId || JSON.stringify(workspaceFilters(saved)) !== JSON.stringify(workspaceFilters(currentWorkspace))) return;
    if (cache.results.length) apply(cache.results);
  }).catch(() => {});
}

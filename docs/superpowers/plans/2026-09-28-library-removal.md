# Scan cancellation and library removal

Approved design: expose cancellation without discarding completed scan data; confirm removal of a library's catalog, vectors and workspace associations without touching original audio. Stop its index thread before removal. Refresh counts, categories and results.

1. Completed: add regression tests for cancellation, atomic removal, workspace cleanup, source preservation and live-scan safety.
2. Completed: implement removal on the serialized query lane with the index control lock; bounded scan shutdown, transactional catalog changes, safe managed-vector cleanup and cache invalidation.
3. Completed: expose cancel and two-step remove buttons; refresh all catalog-dependent UI state and test repeated/failed requests.
4. Completed: focused tests, related regressions and packaged fixture acceptance recorded; built and hash-verified F v29. Both launchers point to v29 for the next launch. Current window remains untouched pending a normal user restart.

Removal preserves saved descriptions/search history, but their old result snapshots can become stale. An empty active workspace remains empty rather than expanding to all libraries. Managed file cleanup failures must not conceal successful catalog removal; return an explicit warning. No recursive deletion of an audio root or arbitrary stored path is permitted.

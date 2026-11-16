# Search history deletion v31

Approved interaction: persistent per-row delete control, multi-select deletion,
and confirmed clear-history. Deleting a parent previews the number of affected
records including descendants. Original audio files are never deletion targets.

The drawer deduplicates parent/child selections, prevents duplicate submissions,
retains failed records, and re-confirms when descendants change before submission.
Clear-history confirms a snapshot of current roots, not newly added independent
searches. The App uses the existing acknowledged deletion controller and stops
batch deletion on failure or controller replacement. Single deletion retains its
existing active-result fallback; bulk removal avoids restoring each intermediate
record. No backend search, ranking or scanning behavior is changed.

Verification: initial new tests failed (3), implementation passes 113 tests across
SearchHistoryDrawer, history-controls-geometry, App.library-usability,
App.search-tree and search-tree-controller. Geometry tests cover narrow sidebars
and keyboard access. Native visual acceptance is not claimed.

Release target: F:/SFX-Desk-Personal/app-library-controls-v31.
Data stays at F:/SFX-Desk-Personal/data; prior versions remain rollback copies.
The project launchers and desktop SFX Desk Personal shortcut target v31.
Running user applications and scans are not stopped by deployment.

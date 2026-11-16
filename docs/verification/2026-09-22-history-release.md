# Formal v10 release

Package: `portable-candidates/history-search-20260922-v10/SFX Desk Personal`.

Both `Start-SFX-Desk.cmd` and `Start-SFX-Desk-GPU.cmd` now point to this package. Their original v9 versions are retained in `.cache/history-v10-release`. The old v9 package remains intact. Close the current desktop normally before reopening; no running desktop was stopped or launched by this release operation.

The package contains the current-source rebuilt GPU worker, including v9 exact-search optimizations and the history concurrency, cancellation and capacity changes described in `2026-09-22-history-hotpath.md`. The unchanged v9 desktop shell, model files and VC runtimes are included. This is the local formal upgrade, retaining the existing `personal-data/default` location, not a clean cross-machine profile.

Verification:

- GPU worker build exit 0: `.cache/history-v10-build.log`.
- Packaged history RPC/restart checks passed across three cleanly exited workers: `.cache/search-tree-verifier-4949afa2-51bb-49a4-a524-693e8e7ba89d/report.json`.
- Packaged CUDA execution, two synthetic audio vector/UCS writes, one corrupt audio skip and semantic search passed: `.cache/gpu-worker-qa-3f21aee928/report.json`.
- Both launchers, both rollback backups, executable existence and unchanged data-location were checked after promotion.
- Full package SHA256 inventory: `.cache/history-v10-release/package-sha256.json`.
- Worker SHA256: `B4A4BE7FADEAFF9B8B03B038F3177E002740D52BFCEC3709185AC561CB903B5C`.

No production scan was started, no catalog/vector generation was replaced, and no native desktop audition or UX acceptance is implied by these isolated worker tests. New history databases use WAL; existing history migrates on next use. Do not copy a live history database without its committed WAL data; use SQLite backup.

Rollback: close the desktop normally and restore the two v9 launcher backups. Do not delete production history, library or vector data. Deferred ANN/provisional-first-page work is not part of this package.

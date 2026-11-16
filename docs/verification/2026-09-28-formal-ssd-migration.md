# Formal F SSD deployment

Historical migration snapshot: the subsequent `2026-09-28-library-controls-v29.md` supersedes the launcher target with `F:/SFX-Desk-Personal/app-library-controls-v29`. The shared F data root is unchanged; the package below remains the v28 rollback installation.

## Active installation

- App: `F:/SFX-Desk-Personal/app/SFX Desk Personal.exe` (unchanged formal v28 executable/worker).
- Profile: `F:/SFX-Desk-Personal/data`.
- Models: `F:/SFX-Desk-Personal/app/resources/models`.
- Both project launchers, `Start-SFX-Desk.cmd` and `Start-SFX-Desk-GPU.cmd`, now launch the F application. They clear inherited `SFX_DESK_DATA_ROOT` so the verified sidecar selects the F profile.
- E source package and `personal-data/default` remain untouched rollback snapshots. Future releases must bind to the F profile, not inadvertently reactivate the E snapshot. No source audio libraries moved; all audio and library paths compare equal.

## Copy and validation

The application was already closed. The migration held the old desktop and worker ownership leases during copying, preventing concurrent application writes. A new destination was required; no mirror deletion or source relocation was performed.

26,051 files / 17,631,693,523 bytes were copied and SHA256-verified, including the complete profile, retained backups, previews, exports and webview data. Transient root ownership lease files were not copied. SQLite WAL files were included from the quiescent profile before opening the copies. Source file size/mtime checks passed after the copy.

The copied main database, semantic text database, history journal and search tree all passed SQLite quick checks. Six active vector-generation paths were safely rebased and checked inside the F profile. Prepared model bindings were recreated only after original/prepared artifact byte verification and validation of their original runtime bindings. The semantic text database binding and managed preview proxy paths were rebased. Source references in historical logs/backups remain historical references.

The packaged-worker check passed:

- 238,395 audio catalog entries, 238,142 vectors; unfiltered browse returned a nonempty first page and 222,515 eligible entries.
- Favorites, file tags, saved searches, collections, playlists, library favorites, layer projects, render jobs, effect presets, workspace state and every source audio path compared equal to E before and after the validation worker.
- Four searches matched the previous SSD comparison's exact first-200 IDs/order/scores and exact total; no approximate retrieval used. The validation adds these four descriptions to search history on F; original history was retained.
- Validation worker closed normally with exit 0 and no remaining reader/process.

Evidence: `.cache/formal-ssd-migration-20260928.json`, `.cache/formal-ssd-validation-20260928/report.json`, `.cache/formal-ssd-migration-copy.log` and `.cache/formal-ssd-validation.log`.

## Timing boundary

First-ever worker launch on the newly relocated profile to full search readiness: **12.256 s**, including new-path validation/cache preparation. This is not a claim of instant startup. Four first searches after readiness: **649, 452, 440, 495 ms**; immediate repeats: **209, 199, 261, 197 ms**. These are packaged backend request/response timings, not native GUI rendering, and not a machine-reboot/OS-cache-cold experiment. Stable 300–400 ms for every unseen query remains unproven.

After successful validation the formal launcher started the F executable (desktop PID 28404, worker PID 3888). The live worker command line names F data and F models. `data/logs/worker-lifecycle.jsonl` records spawned/ready for session `cadc3701-ce5b-40d1-9cae-b934775d9c4f`; that ready event means worker protocol readiness, not measured model-warmup completion. No native UI visual acceptance was performed. No scan/rescan was requested and the full-exit policy is unchanged.

## Rollback

Close the F application normally first. Original launcher copies are in `.cache/formal-ssd-launcher-backup-20260928/`; restoring their contents to the project launchers selects the unchanged E v28 package and its original E sidecar/profile. Do not run both profiles concurrently or assume E contains edits made after migration. Back up the current F profile before any future rollback; reconcile post-migration data rather than blindly overwriting it. The F data and test directories have not been deleted.

# Search scalability foundation

## Implemented, not yet a complete fast-search release

Search responses now include exclusive backend timing phases and a trace ID. Success, errors and cancellation are logged to `logs/search-performance.jsonl`, rotating at 1 MiB with one backup. Query text and file paths are not written to this diagnostic stream. Backend timing explicitly excludes IPC queue time and UI rendering; logging failures do not replace search results.

Vector traversal checks cancellation while waiting for the search lock and between generation lookups/loads. Scan inference cooperatively yields to foreground search before model preparation, between source files and between audio model windows. An already-running native inference call or audio decoder is not forcibly interrupted. Pause/cancel checks remain live while waiting.

The compactor produces bounded, immutable combined generations, fsyncs output before database publication, revalidates generation revisions and source file identities, then changes active generation states in a single transaction. It retains old generations and files; duplicate active file IDs are rejected instead of choosing an embedding silently. Failed publication can leave an unreferenced output directory; it is not searched and is not automatically deleted. Automatic online compaction is not enabled yet.

`scripts/compact_indexes.py` previews eligible libraries by default. `--apply` requires exclusive desktop/worker ownership, no active scan jobs, and makes a SQLite backup before merging. Apply is being validated on an isolated copy; it has not been run on the production profile.

## Evidence so far

- Four timing/cancellation regressions failed before implementation; 90 tests across timing, vector-cache, score and contract suites then passed in 34.59 seconds.
- Four compaction tests passed: bit-identical source rows, bounded work, duplicate rejection and changed-source publication rejection.
- Foreground-priority tests reproduced missing behavior before implementation. Expanded scan/priority/regression suite: 28 passed in 246.40 seconds.
- Full hybrid profiling uses an isolated SQLite/vector copy. An initial copy without local vector files was correctly rejected by relocation validation; full files were copied rather than disabling that protection.
- In the isolated profile, 3,479 Boom One generations became one (55,651 rows), and 1,559 SoundMorph generations became one (24,937 rows). Other active generations were left unchanged. Original source vector bytes were not recomputed.
- Both compaction-only and compact-selection trials passed exact parity for all seven query runs: top-50 IDs, scores, translations and full counts. This is not exhaustive all-query parity.
- The 200k per-file cache ceiling previously prevented the 238k scope selection from being cached. The new separately bounded selection stores sorted integer IDs as packed bytes, validates the same catalog revision and exact scope, and stays within the existing shared 64 MiB cap. Desktop admission supports up to 3m selection IDs subject to that cap; admission is not a 3m latency guarantee.
- Warm repeated queries (armor / spider query / armor sentence), backend seconds: baseline 4.822 / 4.850 / 4.989; compacted plus packed selection 3.212 / 2.174 / 2.476. Primary-eligibility phase fell from 2.179-2.230 seconds to 0.080-0.106 seconds. These short trials overlapped other regression work and are directional, not dedicated p95 acceptance.
- First-call times are not comparable cold-OS-cache runs: baseline was immediately after copying the catalog, while later runs benefited from filesystem cache. No cold-start speedup percentage is claimed. Chinese first-time translation still took multiple seconds and remains a separate bottleneck.

Reports: `.cache/search-engine-20260922/exact-before-compaction.json`, `exact-after-compaction.json`, `exact-after-packed-selection.json`; associated performance traces are in the isolated profile's `logs/search-performance.jsonl`. Production data and launcher are unchanged.

Expanded cache/persistence/service/scheduler regression verification: 329 passed in 278.84 seconds. The first test attempt used a reduced-schema fixture for the new selection-hit test; that fixture correctly declined the trusted whole-selection shortcut. The regression was moved to the existing full-schema catalog fixture, preserving fail-closed behavior on reduced/modified schemas. The corrected suite passed; the earlier superseded run was stopped.

## Candidate package

`portable-candidates/search-foundation-20260922-v7/SFX Desk Personal` contains the unchanged v6 native desktop shell and models plus the rebuilt worker. This is a local upgrade candidate bound to the existing personal-data directory, not a clean redistribution package. The main launcher still points to v6.

PyInstaller build exited successfully. The packaged-worker smoke passed using an isolated synthetic library: two valid audio files produced vectors and UCS classifications, one corrupt file was reported/skipped without pausing the job, semantic search returned the two valid files, actual audio execution used CUDAExecutionProvider, and the worker exited with code zero. Evidence: `.cache/gpu-worker-qa-36934f1c48/report.json` and `worker.log`. This does not prove native UI responsiveness or scanning-active production p95. No production compaction or version switch was performed.

Remaining work: automatic bounded maintenance scheduling, approximate candidate retrieval/recall gates, first-page/lazy result semantics, and 1m/3m scale acceptance. No promise of constant latency or completed ANN support is made by this milestone.

## Authorized production activation, 2026-09-22

After explicit user approval, the previous desktop PID 26464 and worker PID 107896 exited through normal window close. Both `Start-SFX-Desk.cmd` and `Start-SFX-Desk-GPU.cmd` now select v7; prior launchers are preserved in `.cache/release-backup-20260922-v7`, and the v6 package remains available. The package directory retains its candidate name, but these launchers make it the active local release.

Verified new desktop PID 114836 and worker PID 87900 run from the v7 directory. Lifecycle session `0ddd35c5-f9c5-4c69-875e-02180a8b9466` reached `ready` at `2026-09-22T02:48:26Z`. Read-only database check: 238,395 audio records; jobs completed=4, paused=1, no active scan. Existing data-root binding is unchanged. Production index compaction was not run. Native UI search/latency acceptance remains separate from process readiness.

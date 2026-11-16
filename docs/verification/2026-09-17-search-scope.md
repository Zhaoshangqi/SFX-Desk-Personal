# Scoped vector search loading

## Evidence

While the user reported SoundMorph workspace search for 剑鸣 remaining busy, py-spy sampled the live v4 query thread in NumPy memmap construction, called by VectorSearchCache._load. The desktop and worker PIDs remained 50264 and 104248; no new lifecycle failure was recorded. A later sample was idle, so this was not proof of a permanent deadlock.

The read-only production catalog contained 5042 active vector generations and 238142 vector rows. The previous implementation opened every active matrix before checking membership in the allowed file set. Its 256-generation LRU could not retain all fragments. This is a confirmed unnecessary-I/O defect; the exact contribution of OS paging or individual slow file operations to the historical timeout was not measured.

## Change

Look up relevant generation IDs through vector_rows.file_id in bounded parameter batches before opening matrices. Retain generation cleanup, per-matrix identity validation, mapping validation and the original ranking arithmetic. No database schema, vectors or audio files changed.

## Validation

- Two new tests failed before the fix: unrelated-scope file opening and empty-scope file opening.
- 81 tests passed across vector search contract, cache and score suites; `.cache/search-scope-tests.log`.
- Read-only SoundMorph catalog test: 24937 allowed files, cold vector search 1.678 seconds, warm 1.171 seconds. This uses a synthetic unit query vector and excludes translation, model text inference and UI rendering; it is not an end-to-end latency promise. Report: `.cache/diagnostics/search-scope-report.json`.
- Packaged GPU smoke verification passed with real CUDA inference, two successfully indexed synthetic clips, one skipped corrupt clip, and worker exit code 0: `.cache/gpu-worker-qa-362dfd8180/report.json`.
- v5 worker SHA256: E467DCF711104AF326A4DB2ECBE78ECFCB68B5C0DB2053692EF96C657BA093F3. GPU launcher points to `portable-candidates/gpu-search-scope-20260917-v5/SFX Desk Personal`. User approved a normal desktop switch; production end-to-end search acceptance remains open.
- v4 closed normally; v5 desktop PID 96868 and worker PID 102716 reached ready at 2026-09-17T02:42:35Z. Existing profile retained; no automatic scan resume.

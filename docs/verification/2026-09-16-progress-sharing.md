# Progress snapshot replacement failure

## Observed failure

The existing v3 desktop PID 17828 and worker PID 78640 remained alive. Their lifecycle log had no new termination or restart event. Job a217a02b-6890-4d1e-ae65-4cacb4ee8a14 failed at 2026-09-15T16:50:10.734280+00:00 when replacing its local JSON progress receipt raised WinError 5. This establishes the cause of this interruption, not the cause of every historical interruption.

## Repair boundary

- Retry atomic progress-receipt replacement at most four times, with 20/50/100 ms waits.
- On repeated PermissionError, retain the last valid disk receipt, publish current progress in memory with a visible warning, and defer another disk attempt for two seconds.
- Read the current job's status from its immutable in-memory snapshot instead of reopening its receipt while the scan replaces it.
- Keep database/vector write errors fatal. Preserve pause/cancel and corrupt-audio isolation behavior.
- If permission denial persists until shutdown, the last disk progress receipt may be stale; committed index data is not rolled back. Resume still validates/reuses stored components.

## Evidence

Before the change, three new tests failed: transient denied replacement, persistent denied replacement, and a real Windows CreateFileW reader without FILE_SHARE_DELETE. The disk-full test already passed. The actual process holding the historical conflicting handle is not identified; antivirus involvement is not established.

Regression results: `tests/test_progress_sharing.py` plus `tests/test_index_progress_regressions.py`: 21 passed in 275.74 seconds. Existing `tests/test_index_progress.py` plus `tests/test_desktop_indexer.py`: 16 passed in 92.26 seconds. These include the real Windows handle conflict, uninterrupted vector/UCS writes during persistent receipt denial, no duplicate metadata counts, disk/storage failures and manual pause. Logs: `.cache/progress-sharing-green.log`, `.cache/progress-sharing-existing.log`.

Isolated packaged-GPU verification passed: `.cache/gpu-worker-qa-182e37ea98/report.json`, exit code 0. Two synthetic clips received real CUDA vectors and UCS classifications; a corrupt third file was recorded and skipped, and semantic search returned both valid clips. The worker log confirms CUDAExecutionProvider is the actual CLAP audio provider. Build log: `.cache/gpu-progress-sharing-build.log`.

Candidate: `portable-candidates/gpu-progress-sharing-20260916-v4/SFX Desk Personal`. The unchanged v3 native desktop is paired with the rebuilt v4 GPU worker. `Start-SFX-Desk-GPU.cmd` points to v4 for the next launch. Existing v3 processes remain untouched pending user approval. No existing library or production scan was used for these tests. Long-running production acceptance remains open.

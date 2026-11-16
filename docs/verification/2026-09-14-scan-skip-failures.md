# Scan failure isolation verification

## Evidence and scope

The live SoundMorph job was already paused with the startup recovery message. Its persisted receipt shows five metadata errors followed by 2928 newly written vectors. Those metadata errors did not immediately stop vector indexing. The cause of the previous process exit is not established; the read-only Windows event query returned no matching application crash entry.

Five regression cases failed before the patch: unreadable subdirectory, malformed technical header, NaN embedding, zero embedding, and a source removed while saving a vector batch. These are confirmed code-level interruption paths, not a claim that they caused that specific process exit.

The last source named in the interrupted receipt (`SCIWeap_Mine Machine Explosion Mech 5_PSE_SMPH-SW_nC5rM.wav`, 3031288 bytes) was also tested read-only in a separate GPU process. It produced a `(1, 512)` vector with CUDA, exit 0; log `.cache/scan-last-source-probe.log`. This single successful probe does not establish why the earlier process exited.

## Changes

- Per-file metadata/technical-header exceptions are recorded and skipped. Control interruptions, memory exhaustion and SQLite failures are not swallowed as bad files.
- Unreadable subdirectories are recorded; accessible files proceed to vector/UCS indexing. Unseen existing entries remain available when traversal is partial. A missing library root still stops with an explicit error.
- Invalid audio embeddings are rejected before joining a batch.
- Source disappearance/change at batch commit rolls back the unpublished generation, removes only the affected record and retries the remaining batch. Output-storage failures still stop the task rather than losing data silently.
- Vector/UCS failure counters do not double-count a source that already failed classification. Manual pause/cancel remain distinct from file failures.

## Packaged GPU acceptance

- Candidate: `portable-candidates/gpu-scan-skip-20260914-v2/SFX Desk Personal`.
- Worker SHA-256: `01F0FD563F6FCC86BC729B00B2A6AEB43C477D68108E47126D9367023750DA27`.
- Build log: `.cache/gpu-scan-skip-build.log`, exit 0.
- Command: `.venv/Scripts/python.exe scripts/verify_gpu_worker.py "portable-candidates/gpu-scan-skip-20260914-v2/SFX Desk Personal" --corrupt-audio`.
- Receipt: `.cache/gpu-worker-qa-34ddc8bd50/report.json`, passed, owned subprocess exit 0.
- Two valid synthetic WAVs and one corrupt WAV; task completed, two vectors and two UCS results written, one vector/UCS failure retained, semantic search returned the two indexed files.
- Worker log confirms actual CUDA provider and TF32 disabled.
- QA used a separate empty E-drive data directory, not the user's production profile or audio files.

## Source regressions and delivery boundaries

- Final focused suite: **38 passed**, exit 0; `.cache/scan-skip-final-regressions.log`. Command: `.venv/Scripts/python.exe -m pytest tests/test_index_progress_regressions.py tests/test_index_progress.py tests/test_desktop_indexer.py tests/test_gpu_components.py -q --tb=short`.
- Initial broad run: 37 passed and one old expectation failed. The original activation test explicitly required a changed source to fail the entire task; it now requires completed-with-one-skipped while retaining its zero-written/orphan-generation checks. That test passed alone, then the full focused suite passed again. No production-code changes were needed after packaged acceptance.
- `Start-SFX-Desk-GPU.cmd` now targets the separate v2 candidate. Exit the running old version and use that launcher, then manually continue the existing job. The ordinary CPU launcher remains unchanged.
- No full real-library rescan or native desktop interaction acceptance in this change. Native decoder/driver process crashes are outside Python per-file exception handling and are not claimed resolved.
- No failed-only retry UI in this change. Existing incremental scanning and successful-vector reuse remain in place.
- Candidate uses the existing local personal profile; it is not a clean portable distribution. Running application and old CPU/GPU binaries are not replaced or resumed automatically.

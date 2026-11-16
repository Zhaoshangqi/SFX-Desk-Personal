# Short-file grouping acceptance

## Implemented source change

`scan_embedding_groups.py` is a scan-only adapter. The indexer adds existing duration metadata to pending rows and enables grouping only with a CUDA session and scan window concurrency greater than one. CPU and interactive embedding remain unchanged. The current formal prefetch2 package is not modified by source edits.

Up to four consecutive files with known duration <=10 seconds and source size <=16 MiB are prepared through the existing bounded two-file decoder. Actual multi-window audio falls back to full waveform encoding, never truncation. Each independent window uses the original model, normalization and ordered results. No model batching/precision/coverage changes are made.

Expected size/mtime is checked before and after preparation and again when a cached vector is consumed; existing indexer validation and commit-time checks remain. Per-file decode errors are deferred to that file's existing failure path. Group inference errors retry each prepared window separately so one failure does not discard other files. Scan interruption, memory errors and SQLite errors propagate. Cancellation/search checkpoints execute on the owner thread. Cache is bounded to the current group, including when invalid files are skipped before consumption. No speculative vector is committed outside the existing ordered indexer loop.

## Tests

124 focused tests passed. New tests cover bounded admission, ordering/tail, cached-source mutation, long-file boundaries, inaccurate duration fallback, per-file decode/inference failures, cancellation and skipped-cache cleanup. Existing decode, index progress, scan reuse, batching, cancellation and real CPU CLAP/UCS tests also passed.

Actual GPU mixed integration: eight short and two long synthetic files at 44.1/48 kHz, plus one corrupt file. Grouping off/on each wrote ten vectors and reported one vector failure without stopping. Saved vectors/UCS/metadata were exactly equal and source signatures unchanged. Report: `.cache/short-groups-mixed-1790667758637901500/report.json`.

## Real full-ingestion A/B

Same real 48-file short-audio directory, independent empty database per pass. Includes discovery, metadata, decoding, unchanged CLAP, UCS, persistence and finalization. Excludes process/UI startup and optional list preparation; model hash verification is separate. Filesystem caches were not flushed; therefore use the final warm baseline rather than the first pass when calculating improvement.

| Mode | Seconds | Files/s |
| --- | ---: | ---: |
| Prefetch2 first pass | 4.854 | 9.888 |
| Group4 | 1.551 | 30.944 |
| Group4 repeat | 1.519 | 31.600 |
| Prefetch2 warm baseline | 2.408 | 19.935 |

Elapsed-time reduction versus the warm baseline is 35.6%-36.9%. All 48 vectors, UCS labels/confidences, descriptions and keywords matched exactly across runs; source sizes/mtimes unchanged. This is short-file/sample evidence, not a whole-library or million-file throughput guarantee. Long-file processing keeps the previous path.

Report: `F:/SFX-Scan-Isolated-QA/window-ingestion-1790667672351971700/report.json`.

Reproduce with `PYTHONPATH=src`: `.venv-gpu/Scripts/python.exe scripts/benchmark_window_ingestion.py --workers 4 --pipelines prefetch2,group4,group4,prefetch2 --short-files`. Ensure production scan is paused. `scan_short_groups=False` on the benchmark runtime selects the existing prefetch2 baseline.

## Release boundary

Source and isolated GPU verification are complete. Formal v31 still uses previously packaged `prefetch2-release-20260929`; this group4 change has not been packaged/deployed. The existing 0.1.32 patch is unchanged. Packaging verification and a separately identified release are required before claiming users receive this extra short-file gain.

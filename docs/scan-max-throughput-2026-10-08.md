# Exact ingestion throughput investigation

## Contract and scope

No approximation, shortened audio coverage, lower precision, original-weight edits or index identity invalidation. Formal worker remains fast-audio-release-20261008 until a separately accepted package is deployed after normal app closure. No live scan is started for these tests. All test databases and stat fixtures are isolated under F:/SFX-Scan-Isolated-QA. GPU runs check for active formal ai_jobs before each run. Measurements do not establish an absolute hardware/software optimum.

## Rejected GPU scheduling

Lock-only CUDA Graph calls from different caller threads exhausted GPU memory (11465 MiB, 100% GPU use) and did not finish; stopped only the identity-verified isolated benchmark process. This is not a formal-worker failure. Diagnostic: .cache/cuda-graph-serialized-abort-20261008.json. Multiple CUDA caller contexts are a suspected cause, not a kernel-trace-proven root cause. Captured sessions were then restricted to dedicated owner threads with input/output reuse, separate per-shard sessions and explicit shutdown/cancellation handling.

Full ingestion includes capture/session initialization and exact vector/UCS/metadata comparisons on the same 240 local real files (~5.2 GiB):

| Scheduling | Native mean, seconds | Candidate mean, seconds | Decision |
| --- | ---: | ---: | --- |
| One captured owner | 20.782439 | 24.268261 | Reject: slower |
| Two captured owners | 20.207672 | 23.775933 | Reject: slower |
| Unified CUDA stream, no capture | 20.255004 | 37.629940 | Reject: slower |

Reports: window-ingestion-1791457634499787200, window-ingestion-1791457804418917500, window-ingestion-1791457978857857700 under F:/SFX-Scan-Isolated-QA. Original unchanged float32 vectors pass comparisons; later comparisons explicitly compare uint32 bit representations. No candidate math/stream option is shipped. Dedicated-owner and argument-isolation tests reproduce thread ownership and ensure shared buffers never leak across independent returned vectors.

## Million-row durable write experiment

The template contains one million offline synthetic catalog rows plus 4096 owned stat-only fixtures. This is not decoding/CLAP/UCS inference or a million real audio files. Run the real IndexManager._commit_vectors with identical synthetic vectors/classifications, including matrix validation, fsync, source size/mtime checks, vector mapping, UCS/component state and detail_fts updates. Source stats stay unchanged. Audio model, metadata extraction, progress and compaction time are excluded.

ABBA durable commit times: batch sixteen 4.146618/3.318168 seconds; batch 128 .997853/.869954 seconds. Means 3.732393 vs .933904 seconds, roughly 4x write throughput / 75% elapsed reduction in this component. Generation files/groups fall from 256 to 32. Sorted metadata, vector IDs/raw-vector digest and FTS matches are identical. Report: F:/SFX-Scan-Isolated-QA/commit-batches-1791458197158754700/report.json. Do not multiply complete ingestion speed by four based on this result.

## Integrated write policy candidate

Local sources use a bounded 128-vector durable batch; network/unknown sources retain sixteen to avoid expanding network-stat work inside a database transaction. Explicit SFX_SCAN_VECTOR_BATCH overrides are restricted to 16/32/64/128; invalid values safely retain sixteen. Original source checks, fsync, transaction rollback, source-error removal/retry, final remainder and pause-time buffer flush remain unchanged. At most 128 vectors are buffered; their memory payload is small, but an abrupt process/OS crash can require recomputing more uncommitted files than the old sixteen-vector limit. Normal pause flushes the buffer before returning paused state.

Same full real-file ingestion ABBA: old batch sixteen 20.596845/19.838087 seconds; batch 128 19.501825/19.529912 seconds. Write-stage wall time changes .385632/.395103 to .092521/.087440 seconds. All raw-bit stored vectors, metadata and UCS remain equal and sources unchanged. Report: F:/SFX-Scan-Isolated-QA/window-ingestion-1791458623683169500/report.json. First run has additional resampling/startup variation; interpret the robust ~.3-second write-stage saving separately from the ~3.5% mean total change. Do not call this a 4x whole-scanner improvement or a 24-hour two-million-file guarantee. Confirm reversed-order runs before accepting a stable total-throughput percentage.

Tests cover complete remainder commit, conservative network policy, bounded overrides, pause flushing a below-threshold buffer and resumed vector reuse. Existing scanner/source-change/rollback/compaction regressions remain acceptance gates. Packaging, actual packaged scan/rescan/error/exit QA and normal-close backup/deployment are separate gates, not implied by source-level tests.

## Reversed order, regression and packaged acceptance

Reversed-order complete ingestion gives batch 128 22.667230/19.538108 seconds versus batch sixteen 19.822080/19.803578 seconds. All raw stored vectors, metadata/UCS and source signatures match the first old-batch reference database. The first candidate run has higher resampling/prefetch/startup time (summed concurrent resampling 18.30 s vs later 10.75-10.92 s), while inference remains ~17.6 s. The mean whole-ingestion speedup does not reproduce across both orders: do not report a stable total-throughput percentage or hide that outlier. Write-stage time does reproduce: .090026/.087920 vs .398385/.384232 s (~77% lower). Report: F:/SFX-Scan-Isolated-QA/window-ingestion-1791459645307000800/report.json. The accepted benefit is durable-write cost, not a guaranteed overall scanner multiplier; import/cache/system variation and model inference still dominate.

Scanner, source-change, cancellation, progress, pipeline, storage-policy, GPU-artifact and scheduling tests: 91 passed. Compaction and incremental-maintenance tests: 23 passed. The explicit pause test retains four below-threshold buffered vectors, then a resumed scan reuses those four and writes the remaining seventeen. No original model or data identity is changed.

Candidate worker: portable-candidates/commit-batch-release-20261008, 346 files, only executable/pkg/base_library.zip differ from the accepted fast-audio release. Pkg SHA256 4830a92fcd395ab30d8b8d71f88da41a5a57abee9100bd001bcbaa03c78d0327. Actual packaged CUDA QA scans 130 one-second synthetic audio files plus one corrupt file, checks durable generation sizes [128,2], skips the bad file without pausing, adds one file on rescan while reusing all 130, passes English/Chinese semantic search and exact translation math, and exits normally with code zero. Fast-audio acceptance/provider markers are present. Report: .cache/gpu-worker-qa-0e8aec4241/report.json. This is packaged correctness acceptance, not native UI throughput or a full million-real-file ingestion test.

At the end of the 2026-10-08 investigation, formal replacement was deferred pending normal closure and user authorization. The build was an internal staged worker candidate, not a newly generated end-user installer.

## Formal deployment and remaining headroom, 2026-10-09

User authorized replacement; live process inspection confirmed the desktop and all owned workers were closed. Safe staged-copy/hash validation and worker/SQLite backups preceded replacement. Candidate commit-batch-release-20261008 is now deployed at F:/SFX-Desk-Personal/app-library-controls-v31. Database backup: F:/SFX-Desk-Personal/backups/scan-worker-20261009-100240; previous worker: resources/worker-backup-20261009-100240. All 346 deployed files match candidate hashes. Live/backup/predeployment comparison retains 5 libraries, 259530 audio files, 387042 vector rows, all four complete ai_job records and all 6393 generation identity/state/matrix-path tuples. All five original ONNX model hashes and the original manifest remain unchanged. Desktop PID 48996 and worker PID 57232 reached a new lifecycle ready event; no scan was started. Report: .cache/commit-batch-deployment-20261009.json. This proves deployment and data retention, not native UI throughput or listening acceptance.

Additional CPU-only diagnostic uses a synthetic 10-second 96k waveform, unchanged production resample_audio, three fresh Python processes and six calls per process. After deployment finishes, first calls take 1.023471/.554018/.540680 seconds; subsequent calls take about .009-.010 seconds, and every result matches raw uint32 bits. OS caches are not cleared; this is fresh-process, not cold-disk measurement. Report: .cache/resample-postdeploy-diagnostic-20261009.json. An earlier diagnostic overlapped deployment copy/hash work and had a 17.096-second outlier; preserve that evidence but do not attribute it to ordinary scanner performance. Moving lazy imports could hide a one-time delay, not multiply sustained throughput.

The existing full real-file benchmark still has about 17.6 seconds of inference in roughly 19-20 seconds total. CPU resampling sums overlap concurrent inference and must not be added to total time. Most further large gains require a faster mathematically equivalent model execution path, not more write batching or blindly increasing concurrency. True multi-window model batching changes the fixed [1,480000] export and requires independent complete-window/raw-bit acceptance; it is not enabled. The isolated million-row durable-write improvement is retained, while network/unknown sources still use sixteen-record commits. Neither a global speed maximum nor a 24-hour two-million-file guarantee has been established.

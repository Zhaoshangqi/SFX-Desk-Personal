# Network ingestion worker package acceptance

## Scope and launch policy

The frozen GPU worker defaults to SFX_SCAN_PIPELINE=1, SFX_SCAN_METADATA_WORKERS=16 and SFX_SCAN_AUDIO_PREFETCH_DEPTH=4. Metadata remains serial for local sources. Existing per-file memory/duration guards and cooperative pause/cancellation remain. Explicit process environment overrides permit rollback; no Windows-wide settings or production files are changed. Source workers retain their experimental opt-in defaults. Ahead resampling/decode16, approximate retrieval, changed precision, cropped audio, altered original weights and persistent background execution are not enabled.

## Build and acceptance

PyInstaller external-archive build completes in198.15 seconds. Worker dependency inventory remains346 files. Only sfx-worker.exe, sfx-worker.pkg and _internal/base_library.zip change against commit-batch-release-20261008. Three profile regression tests fail before implementation, then81 profile/prefetch tests pass in22.68 seconds.

Actual frozen QA covers130 generated45-second48kHz files plus malformed RIFF. Pause preserves31 committed vectors; resume reuses31 and completes the rest. Incremental rescan writes one newly added vector, reuses130 and skips the broken file. CUDAExecutionProvider and the source-bound fast audio raw-bit self-check are confirmed in the real worker log; profile settings are not supplied by the harness. English and Chinese searches pass, stdin EOF exits0. Report: .cache/gpu-worker-qa-69aee2fa3c/report.json. Separate45-second96kHz scan/rescan also passes: .cache/gpu-worker-qa-3d7f07ca7f/report.json.

General packaged RPC acceptance passes: reports/packaged-worker-2026-10-09-125405.json. It covers exact retrieval policies, result scopes/paging/history, reference upload and stereo preview, scheduling cancellation, tags/playlists, backup/restore, rendering, sample-exact clipping and model-free saved-search restart. It does not establish native UI visual performance, listening quality, real OS drag/drop or a clean-machine installer acceptance.

Two harness/staging issues are resolved without weakening production guards: discovery must include the single MP3 as well as2661 WAVs, and the capability expectation must include thumbnail/audition lanes. Shared hard-linked QA decoder files are detached into identical single-link copies because reference-preview security rejects linked decoder files. Formal decoder files already have one link; no product code is changed for this staging issue.

## Real network old/new package ABBA

Read-only Household Source,2662 files/about1.15GiB; fresh isolated databases on F SSD and separate worker process per run. No source runtime monkeypatches or explicit profile environment settings. Time is start_scan RPC through completed durable saving/refresh, including first scan model initialization; it excludes worker/desktop startup and UI rendering. OS caches are not flushed.

| Run | Package | Seconds |
| --- | --- | ---: |
| A1 | Old accepted worker |92.694245|
| B1 | New frozen default profile |74.212812|
| B2 | New frozen default profile |74.217089|
| A2 | Old accepted worker |95.734492|

Mean elapsed94.214368 versus74.214950 seconds, throughput+26.95%, elapsed-21.23%. All stored float32 vector uint32 bit patterns, descriptions/metadata and UCS results match. Nine identical metadata parse failures occur in each run; vector/UCS failures are zero. Source size/mtime signatures are unchanged and every worker exits0. Report: F:/SFX-Scan-Isolated-QA/network-package-qa-34858da5f4/report.json.

These frozen-package results supersede optimistic extrapolation from the earlier source benchmark; do not present the earlier45% source-level gain as the package result. The37369-file native scan is not rerun and the target of halving whole-library elapsed remains unmet. No stable2000000-file or24-hour guarantee is established.

## Delivery boundary

Candidate: portable-candidates/network-headroom-release-20261009. The dated release ZIP contains only the three changed worker files, baseline/updated hashes, model identity requirements and acceptance notes. It is a worker upgrade acceptance package, not a clean installer or a self-contained copy for another computer. Existing GPU dependencies/models are required and the prior worker inventory must match. Formal deployment remains deferred until separately authorized normal closure, backup and verified replacement. No production scan is started and no personal index/history or source audio is included in the delta.

Verified deliverable: releases/network-headroom-update-20261009/SFX-Desk-Personal-Scan-Update-20261009.zip,26206247 bytes. SHA256 f3926d50857ed2d528924ec0468e2147233db2c443c14baab41137df8c290a9d, with adjacent .zip.sha256. ZIP CRC, all three contained payload hashes and manifest read-back pass. All346 formal worker files still match the older accepted baseline; all five original model hashes and original manifest are unchanged in candidate/formal. Current production remains six libraries/296899 files/five completed tasks. Release identity report: .cache/network-package-release-20261009.json. Physical vector_rows includes retired mappings and is not a distinct embedding count.

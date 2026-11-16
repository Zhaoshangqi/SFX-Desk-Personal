# Verified GPU operator release, 2026-10-08

## Change and compatibility

The original CLAP graph has CPU Resize and reflect Pad operators. A worker-owned optional execution graph replaces those two operators with float32 CUDA Gather/arithmetic, preserving original coefficients, accumulation order, signed-zero handling, reflect endpoints, every original initializer and every other node. This is not a new model, approximate embedding, shorter window, batching export or search algorithm change.

The original resources/models files remain unchanged. Runtime uses the original model path for index/model identity. The optional worker artifact is bound to source SHA256 27496699dda78e084b5726f63188a57283c570f67464ce9385d0cbc696a275c6, derived SHA256 a06933f68696defa8dcde9afab3ee0419ca50e307bc95e826562539b96cba1b7, recipe cubic-align-corners-f32-signedzero-reflect-gather-v1 and ONNX Runtime 1.23.2. Other runtime versions/source hashes fall back rather than silently accepting an unverified graph.

Loading checks file identities and both hashes, actual CUDA availability, three full-model raw uint32 vector comparisons (silence, seeded noise, boundary impulses) and unchanged signatures. CPU, missing/mismatched artifact, failed self-check or failed CUDA inference uses the retained original session. Cancellation propagates. Nonfinite candidate results use original inference for that request. Frozen packages ignore development artifact overrides. TF32 stays disabled. No concurrent CUDA Graph execution is enabled.

The retained original GPU session increases model memory and the startup self-check has a cost; both are included in the integrated ingestion timings below. Model/session loading is lazy, so this audio-only change does not claim a new cold semantic-search speedup.

## Integrated acceptance measurements

Same read-only local NVMe corpus: 240 real audio files, about 5.2 GiB; new isolated database for each run. Complete metadata/decode/full-window resampling/CLAP/UCS/persistence. No live scan, cache flushing or source modification. Process/UI startup and frontend refresh are excluded; stage durations overlap and cannot be summed. Original model hash verification is reported separately.

| Original / verified ABBA | Seconds |
| --- | ---: |
| Original first | 26.427395 |
| Verified first | 19.185783 |
| Verified second | 19.435648 |
| Original second | 25.228299 |

Original mean 25.827847 s; verified mean 19.310716 s; elapsed reduction 25.23%. Every run passes exact stored vector, metadata and UCS parity and unchanged source signatures. Report: F:/SFX-Scan-Isolated-QA/window-ingestion-1791454601897370200/report.json. Earlier reversed-order isolated operator runs reproduced 20.28%-27.57% gains; see scan-cubic-operator-validation-2026-10-08.md. None is a universal million-file estimate or native UI throughput measurement.

Integrated format QA passes raw-bit equality on 15 stereo float WAV cases / 30 complete windows: silence, boundary impulses, random stereo at 24/44.1/48/96/192 kHz, 12 seconds plus one sample. Report: .cache/fast-audio-format-qa-20261008/report.json. This supplements real-file parity, not exhaustive arbitrary-codec/GPU validation.

## Remaining bottlenecks investigated

After operator integration, eight versus sixteen window workers gives means 20.549257 versus 19.966924 s: reducing workers regresses about 2.9%. Keep the existing bounded sixteen-worker local policy. Report: F:/SFX-Scan-Isolated-QA/window-ingestion-1791454908208142900/report.json.

Prefetch depth four versus two gives means 18.905681 versus 19.383225 s, but the later depth-two run is 18.994000 s, close to depth-four runs 18.887019/18.924342. This is insufficient to establish a reproducible additional gain; no deeper-prefetch production change. Report: F:/SFX-Scan-Isolated-QA/window-ingestion-1791455041841876000/report.json. Remaining wall time is dominated by full-window resampling/inference (~16.8 s combined), not metadata/UCS/persistence. Network reads can still dominate other libraries; do not extrapolate NVMe results to those.

The serial CUDA Graph experiment improves only about 6.6% serial cached-window inference and cannot be enabled on the production concurrently shared session. A future graph-aware scheduler needs its own end-to-end and memory acceptance, not an assumed additive gain. The current change preserves the already-accepted resampling and storage-aware scheduling.

## Build and deployment gates

Reproduce the graph with the existing inspection-only environment: scripts/benchmark_cubic_resize.py --gpu-pad; then scripts/verify_cubic_probe.py in the GPU environment, and inspect all original initializers/non-Resize/Pad nodes. Only the audited artifact above is staged as .cache/fast-audio-release/audio.onnx with its bound manifest. ONNX inspection is not installed as a runtime dependency.

Build scripts/gpu-worker-external.spec, stage scripts/stage_prefetch2_release.py against resample-release-20261008, and run scripts/verify_gpu_worker.py with --require-fast-audio. The optional artifact adds exactly two worker files. Packaged QA must include actual CUDA, corrupt-file skip, incremental reuse, long audio, Chinese/English search and normal exit. Backup the closed formal worker/database before scripts/deploy-scan-worker-20260929.ps1 -RequireClosed. Preserve libraries, vectors, source models and job state; do not trigger a scan or claim user visual acceptance. Installer rebuilding is outside this worker-only release.

Regression: 336 passed, one optional ONNX reference skipped in the GPU environment; three operator tests separately passed in the existing CPU inspection environment. The regression includes frozen decoder isolation, cancellation, hash/runtime binding, signed-zero/raw-bit rejection, candidate provider checks, missing/deleted artifact, native fallback and nonfinite output handling.

Build candidate: portable-candidates/fast-audio-release-20261008; 346 worker files, exactly two added artifact files and only executable/pkg/base_library.zip changes to existing files. Worker pkg SHA256: 08cad1e9d74e10a207e8069681540ce3f1ae2d60b18f09dbc5d2453c6c7ce879.

Actual packaged CUDA QA at 96 kHz with 45-second audio, corrupt-file skip and incremental rescan passes. First scan writes two vectors/UCS entries and skips one bad file without pausing; rescan writes one new entry, reuses two and skips the same bad file. Chinese and English semantic searches and exact translation math pass; worker exits normally with code zero and logs accepted fast graph / CUDA / TF32 disabled. Report: .cache/gpu-worker-qa-c42ee02502/report.json. A second actual packaged run with SFX_FAST_AUDIO=0 at 192 kHz also passes corrupt-file skip, incremental reuse, Chinese/English retrieval and normal exit, with no fast-graph acceptance marker. Report: .cache/gpu-worker-qa-ccb5cbc78f/report.json. This is actual original-graph fallback on CUDA, not a claim of packaged CPU-only throughput.

## Formal replacement verified

After the user normally paused/closed the app and owned processes were verified absent, deployed at 2026-10-08 18:39:23 +08:00 to F:/SFX-Desk-Personal/app-library-controls-v31/resources/worker. The new pkg hash matches the staged/accepted package. Worker backup: F:/SFX-Desk-Personal/app-library-controls-v31/resources/worker-backup-20261008-183809; database backup: F:/SFX-Desk-Personal/backups/scan-worker-20261008-183809. Original worker backup hash matches the predeployment hash.

Read-only live and backup checks retain five libraries, 259530 audio files and 387042 vector rows; all four completed jobs and all 6393 active/retired generation identity/state/path rows remain unchanged. Original audio model and source manifest hashes remain unchanged. Deployed artifact hash and 346-file count are verified. Report: .cache/fast-audio-deployment-20261008.json. The formal desktop PID 39572 and worker PID 47512 report ready in the lifecycle log at 18:39:24. No scan was started automatically, no original audio/index was rewritten, and no new installer was generated. This establishes deployment/readiness, not new native UI ingestion throughput or listening acceptance. The existing worker.log path errors have last-write time 14:44:52, before this deployment; they are not evidence of a new worker startup failure.

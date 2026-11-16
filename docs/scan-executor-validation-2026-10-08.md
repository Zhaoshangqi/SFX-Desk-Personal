# Remaining inference overhead investigation

The deployed resample-release-20261008 remains the acceptance baseline. This iteration measures the same 240 local audio copies, unchanged float32 CLAP, complete audio windows, metadata, UCS and persistence. Formal scans are checked read-only before each run; active scans cause the benchmark to refuse execution. No original audio, live database, model or vector index is modified.

Twenty-two actual CUDA full-ingestion runs compare temporary per-file executors, benchmark-only bounded reuse, 8/16 window-worker counts and an integrated scan-owned reuse prototype. All vectors match bit-for-bit; full metadata/UCS output and source size/timestamp signatures match. Process/UI startup and hash verification are excluded, model session initialization is included, and OS caches are not flushed.

Early results fluctuate substantially under other GPU/CPU workloads. Initial baseline 43.562 seconds and reuse 31.769/31.535 seconds must not be presented as a large speedup: subsequent baseline measurements range from 25 to 42 seconds. GPU utilization observed outside our benchmark was 32-49%, with browser and REAPER CPU activity. No external process was stopped and no hardware clock, power or driver setting was changed.

An instrumented reverse ABBA prototype comparison produced isolated 41.944/42.243 seconds versus reuse 40.892/41.121 seconds, about 2.58% less wall time. Submission totals dropped from about 5.9 seconds to 0.1-0.14 seconds; these intervals overlap inference and cannot be claimed as equal wall-time savings. Eight worker runs were slower than sixteen in the same six-run experiment.

The integrated production-path prototype failed final acceptance. Reverse ABBA produced prototype 27.480/26.800 seconds versus baseline 25.654/25.882 seconds. Means: 27.140 versus 25.768 seconds, about 5.3% slower. Therefore the production module, runtime executor override and audio-prefetch cleanup callback were removed. Only isolated benchmark tooling/tests and evidence remain. No slower candidate is built or deployed.

Reports under F:/SFX-Scan-Isolated-QA:

- window-ingestion-1791438693870835500/report.json: four initial prototype runs.
- window-ingestion-1791438950171901800/report.json: six worker-count/prototype runs.
- window-ingestion-1791439520430749000/report.json: four instrumented reverse ABBA runs.
- window-ingestion-1791439924188543800/report.json: four first integrated runs, still fluctuating.
- window-ingestion-1791440106816132100/report.json: four final integrated runs showing regression.

An isolated ONNX trace on four local audio files recorded 7536 CUDA node events and 24 CPU node events. CPU nodes were Pad and Resize (12 each); the Resize node is node_upsample_bicubic2d with input [1,1,1001,64] and output [1,1,1024,64]. Node timings overlap and are not a throughput estimate. Trace/report: .cache/gpu-node-profile-1791439276493230300.

Directly enabling CUDA Graph failed session creation because not all computation nodes were assigned to CUDA. This matches the documented requirement that all graph nodes use CUDA; CPU fallback cannot simply be disabled to bypass unsupported nodes. See https://onnxruntime.ai/docs/execution-providers/CUDA-ExecutionProvider.html and https://github.com/microsoft/onnxruntime/blob/main/include/onnxruntime/core/session/onnxruntime_session_options_config_keys.h. No model graph, precision or execution provider defaults were changed. Future investigation should target this backend boundary rather than increase scanning read concurrency or claim a universal speed limit from this sample.

Final rollback validation: 284 scanner/benchmark regression tests pass in 53.43 seconds. The updated benchmark-only tests pass again (3 tests). Recursive bytecode comparison, ignoring file/line metadata, confirms runtime.py and audio_prefetch.py match the previously built resample-release-20261008 code. Formal worker package hash remains F13882A3F2FF7D6E7192611A204C965284D3644AAF5BE6709D2AF80FF83D0E42. Read-only formal counts remain 5 libraries, 259530 audio files and 387042 vector mappings. No new package was built or deployed, and no scan was automatically started or stopped.

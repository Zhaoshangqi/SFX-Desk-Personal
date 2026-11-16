# Inference tuning validation, 2026-10-08

## Scope

Twenty complete CUDA ingestion runs on the same 240 verified local audio copies (about 5.2 GiB). Each run uses a fresh isolated database and includes discovery, metadata, decoding, resampling, unchanged CLAP inference, UCS classification and persistence. Process/UI startup, frontend refresh and separately reported model hashing are excluded. OS caches are not flushed. Stage measurements overlap and cannot be added to wall time. No production scan was interrupted or started. All vectors are compared bit-for-bit, with exact metadata/UCS equality and unchanged source size/mtime signatures.

## CPU threads: eight runs

ONNX intra-op counts 2,1,4,8,8,4,1,2; concurrency remains sixteen and input precision/model/window coverage are unchanged.

| CPU threads | First run, seconds | Reverse run, seconds |
| --- | ---: | ---: |
| 2, current | 43.5877 | 30.9486 |
| 1 | 31.0735 | 30.8749 |
| 4 | 31.1020 | 31.4356 |
| 8 | 30.9876 | 31.3833 |

The first run is markedly slower than the rest; attributing the difference to CPU thread tuning would be misleading. Reverse runs do not demonstrate a useful stable improvement. Retain the existing two-thread configuration.

Report: F:/SFX-Scan-Isolated-QA/window-ingestion-1791451635885331400/report.json.

## Thread-local I/O binding: four runs

Prototype uses independent bindings/output buffers for each thread, CPU input (the model starts with CPU Pad), CPU float32 output and copied results to prevent later calls mutating retained vectors. No model graph or provider configuration changes.

- Normal calls: 30.5448 / 30.7843 seconds, mean 30.6646.
- Bound calls: 30.2249 / 30.9687 seconds, mean 30.5968.
- Apparent mean reduction about 0.22%; results overlap and reverse ordering does not confirm a meaningful gain. Retain normal calls.

Report: F:/SFX-Scan-Isolated-QA/window-ingestion-1791451972243046600/report.json.

API references: https://onnxruntime.ai/docs/performance/tune-performance/iobinding.html and https://onnxruntime.ai/docs/api/python/api_summary.html. I/O binding is not a guarantee of acceleration for this graph, whose unsupported CPU nodes still require internal transfers.

## Bounded rolling window replenishment: eight runs

Prototype refills at most sixteen pending windows when any task completes, rather than waiting for the entire batch. Results are restored to original window order; initial session warmup and cancellation/join behavior are retained.

- First reverse ABBA: batch 31.7283 / 32.0544; rolling 30.8960 / 31.9956. Apparent mean reduction about 1.40%.
- Repeated ABBA: batch 30.7779 / 30.8422; rolling 30.8262 / 30.8197. Rolling is about 0.042% slower by mean; the apparent earlier gain does not reproduce.
- Therefore retain the production batch scheduler. No isolated time difference is promoted to a product speed claim.

Reports: F:/SFX-Scan-Isolated-QA/window-ingestion-1791452119508104900/report.json and F:/SFX-Scan-Isolated-QA/window-ingestion-1791452271275172100/report.json. The second comparison also verifies vectors/metadata against a baseline database from the first comparison.

## Acceptance

292 scanner and benchmark regression tests pass in 40.09 seconds, including independent I/O buffers, out-of-order completion restoration, cancellation joining running tasks and invalid benchmark settings. Only benchmark tooling, tests and documentation are added; no production inference or scanning code is changed, and no new package is built/deployed.

Read-only verification: live formal package SHA256 remains F13882A3F2FF7D6E7192611A204C965284D3644AAF5BE6709D2AF80FF83D0E42, matching resample-release-20261008 deployment receipt. Counts remain five libraries, 259530 audio files and 387042 vector mappings; all four existing scan jobs are completed.

These measurements do not establish an absolute hardware speed limit, network throughput, cold-start search latency or GUI acceptance. Further large gains require evidence from deeper operator/backend profiling rather than increasing CPU threads or replacing inference calls indiscriminately.

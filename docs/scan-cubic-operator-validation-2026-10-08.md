# CPU fallback investigation, 2026-10-08

## Root and numerical contract

The fixed model resizes [1,1,1001,64] to [1,1,1024,64] using cubic interpolation, align-corners, coefficient -.75, antialias off and unchanged width. Original profiling places Resize and reflect Pad on CPU. The Resize event has no intra-op subthread work, explaining why increasing intra-op thread counts did not improve this part. Original ORT traces measure node execution/launch intervals, not a native CUDA kernel timeline; no Nsight CLI was found on PATH.

An isolated graph uses fixed float32 cubic coefficients and clamped gather indices, ordered Mul/Add accumulation and explicit signed-zero normalization. Initial testing found a negative-zero mismatch in 128 endpoint elements despite zero numerical error. GPU float Equal also fell back to CPU in this opset. The corrected graph uses CUDA Abs/LessOrEqual/Where and preserves negative-zero behavior in tested samples; it does not switch to nearest or linear interpolation.

Reflect padding is then replaced by a pure gather with the same endpoint exclusion and [512,512] padding. Both operator transforms preserve all original 303 initializers byte-for-byte and all other model nodes byte-for-byte; original model SHA is unchanged. Derived artifacts are isolated under .cache/cubic-probe-fixed2-20261008 and .cache/cubic-pad-probe-20261008. Preparation explicitly rejects unexpected input shapes and Resize/Pad attributes.

References checked: https://raw.githubusercontent.com/microsoft/onnxruntime/main/onnxruntime/core/providers/cpu/tensor/upsample.cc and https://onnxruntime.ai/docs/execution-providers/CUDA-ExecutionProvider.html#using-cuda-graphs-preview. Actual numerical acceptance is against installed ONNX Runtime 1.23.2, not inferred solely from current upstream source.

## Operator and full-vector verification

The corrected standalone operator passes raw uint32 equality for 23 finite-input samples: twenty random arrays, positive zero, negative zero and a representative log-spectrum range. Native CPU Resize averages roughly 17 ms; corrected CUDA operator roughly .34-.36 ms. These measurements include profiling and are not end-to-end speedup claims.

Each candidate additionally passes raw 512-dimensional vector bit equality on ten complete real files / thirty model windows against the original graph, with no shortened window coverage. The Resize-only graph retains CPU Pad; the Resize-plus-Pad graph has no CPU compute events in the verified full-model trace. Source size/mtime signatures and original model hash are unchanged. See preparation.json, verification.json and weight-audit.json under the corresponding .cache directories.

## Complete ingestion: sixteen runs

Every run discovers and imports the same 240 local NVMe audio copies (about 5.2 GiB) into a fresh isolated database, including metadata, decode, unchanged resampling/window coverage, CLAP, UCS and persistence. Model hashing is measured separately; process/UI startup and frontend refresh are excluded. OS caches are not flushed. Stage timings overlap. Each comparison asserts exact vectors, metadata/UCS equality and unchanged source signatures; later comparisons also reference the first original-graph database. No live scan was stopped, cancelled or started.

| Candidate | Order | Native mean, seconds | Candidate mean, seconds | Elapsed reduction |
| --- | --- | ---: | ---: | ---: |
| Resize only | native/derived/derived/native | 27.231508 | 21.239563 | 22.0037% |
| Resize only, repeat | derived/native/native/derived | 24.434839 | 21.051884 | 13.8448% |
| Resize and reflect Pad | derived/native/native/derived | 25.738080 | 20.519415 | 20.2760% |
| Resize and reflect Pad, repeat | native/derived/derived/native | 26.037674 | 18.859396 | 27.5688% |

Unlike prior executor/thread experiments, gains reproduce with reversed ordering. Load still varies, so report the local paired ranges, not a universal or million-file throughput guarantee. Reports under F:/SFX-Scan-Isolated-QA:

- window-ingestion-1791453204765734500/report.json.
- window-ingestion-1791453347708168700/report.json.
- window-ingestion-1791453465716216800/report.json.
- window-ingestion-1791453657888447900/report.json.

## CUDA Graph diagnostic

After removing both CPU operators, a real session with CUDA graph capture enabled successfully loads and runs with persistent GPU input/output OrtValues and I/O binding. It passes raw-bit parity on all thirty cached real windows. Single-thread ABBA with transfer and equality checks gives plain .3311795/.3273388 seconds and graph .3086217/.3060943 seconds; load plus initial capture is .299648 seconds. This roughly 6.6% serial inference reduction is not a full-ingestion gain and must not be added to the scan percentages. CUDA Graph does not support concurrent Run on the same session, so the sixteen-worker production scheduler cannot simply enable this option. Report: .cache/cubic-pad-probe-20261008/cuda-graph-report.json.

## Regression and deployment boundary

The GPU-runtime scanner/benchmark suite passes 295 tests with one optional ONNX reference test skipped in 34.33 seconds. All three operator tests, including that reference test, separately pass in the existing CPU inspection environment. No runtime dependency was installed or changed. Formal package SHA remains F13882A3F2FF7D6E7192611A204C965284D3644AAF5BE6709D2AF80FF83D0E42; read-only live counts remain five libraries, 259530 files and 387042 vector mappings, with four completed jobs.

This turn adds investigation tooling, tests and isolated graphs, not production behavior. No worker/installer build or deployment is performed. Native UI throughput, other GPUs/ORT versions, network libraries, abnormal numeric inputs, more codec/sample-rate cases, cancellation of the actual derived packaged worker and cold search latency are not established by this corpus. Before production integration, implement verified-source/derived-artifact binding and native CPU/failure fallback, expand those cases, and avoid invalidating existing vectors simply because an equivalent execution graph has a new file hash. Original model, weights and indexes must remain recoverable.

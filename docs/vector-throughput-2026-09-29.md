# GPU and complete ingestion throughput, 2026-09-29

## Scope and safety

RTX 3060 12 GiB, existing float32 CLAP audio model, TF32 disabled. No model weight, window length, overlap, aggregation, classification or search-policy changes. Original network audio and production database were read-only during benchmarking. All benchmark scan writes went to unique directories under `F:/SFX-Scan-Isolated-QA`. Measurements below were made on source; the subsequent authorized formal deployment is recorded separately.

## Formal deployment

User authorized replacement after the benchmarks. On 2026-09-29 at 11:34 local time, candidate `vector-throughput-release-20260929` replaced only the worker under `F:/SFX-Desk-Personal/app-library-controls-v31/resources/worker`. GUI, production models and library paths were retained. The previous app closed normally; no production scan was started.

- Fresh regression run: 75 passed. Build completed successfully.
- Packaged QA: `.cache/gpu-worker-qa-1e5b8baecc/report.json`, passed with 45-second multi-window files, CUDA, corrupt-file skip, incremental rescan, English/Chinese semantic searches, exact translation math and normal exit code 0.
- Installed PKG SHA256: `F0B046A9613A167BBD09F55926ABEE531DFE13AE9B8D5BFC6D691AB42B51079A`; all 344 staged worker files were hash-checked before replacement.
- Old worker: `F:/SFX-Desk-Personal/app-library-controls-v31/resources/worker-backup-20260929-113319`.
- Database backup: `F:/SFX-Desk-Personal/backups/scan-worker-20260929-113319`.
- New desktop PID 38140 and worker PID 39228 were verified at the exact formal paths. Lifecycle ready event occurred at `2026-09-29T03:34:12.102163800+00:00`, with data rooted at `F:/SFX-Desk-Personal/data`.
- Production and pre-replacement backup counts match: 4 libraries, 238622 audio-file rows, 318990 vector rows; zero active scan jobs. Vector rows include stored generations and are not a unique-audio count.
- This verifies deployment and backend readiness, not a new UI audition or million-file performance acceptance.

## Inference bottleneck

`scripts/benchmark_gpu_throughput.py` loads 10 previously selected real files, yielding 33 unchanged model windows. The timed section repeats these windows from RAM; it excludes discovery, decoding, resampling, classification, persistence and UI. Model loading and decoding are recorded separately. This is a short inference throughput experiment, not million-file acceptance.

| Intra-op threads | Concurrent calls | Timed windows | Windows/s |
| --- | --- | --- | --- |
| 2 | 1 | 660 | 21.1095 |
| 8 | 1 | 660 | 21.1003 |
| 1 | 3 | 660 | 57.3861 |
| 2 | 4 | 1320 | 63.8951 |

Four-call throughput after initial faster rounds was about 56–66 windows/s. Baseline and candidate embeddings matched element-for-element, maximum difference zero, including a comparison across saved baseline/candidate vector arrays.

ORT profiling of a separate serial pass reported 1,124,859 microseconds in the CPU `node_upsample_bicubic2d` Resize node versus 1,635,715 microseconds total attributed CPU/CUDA node time. These are profiler-attributed durations, not a complete end-to-end wall-time breakdown. Increasing intra-op threads alone did not help. Bounded independent calls overlap the CPU fallback work and GPU execution without altering the model graph.

Raw reports: `.cache/gpu-throughput-1790650967551251800`, `...1790651031905155000`, `...1790651097004172900`, `...1790651143669696100`.

## Real directory A/B

`scripts/benchmark_window_ingestion.py` scanned an actual 240-file leaf directory from the Assault Weapons library. No injected directory listing or copied/synthetic audio. Mean duration 43.9505 seconds, 1,992 windows, about 5.214 GiB; 40 files are 96 kHz mono and 200 are 96 kHz stereo. This long gun-sound sample is not representative of all one million hypothetical files.

Each run starts with an empty isolated database and new audio/UCS sessions. It includes directory traversal, metadata, decode/resampling, vectors, UCS, database and vector-generation writes, and normal scan finalization. It excludes process startup, model hash verification (reported separately), frontend rendering and optional material-list preparation disabled by default. OS/network caches were not flushed. The first baseline overlapped short regression-test activity; the final baseline avoids relying on that first timing.

| Run order | Window workers | Seconds | Vectors/UCS written | Failures |
| --- | --- | --- | --- | --- |
| 1 | 1 | 215.392 | 240 / 240 | 0 |
| 2 | 4 | 123.079 | 240 / 240 | 0 |
| 3 | 4 | 142.862 | 240 / 240 | 0 |
| 4 | 1 | 200.995 | 240 / 240 | 0 |

Window concurrency reduced complete-processing time by about 29–39% against the warm final baseline. All file vectors, UCS labels/confidences, descriptions and keywords matched exactly; source size/mtime signatures remained unchanged.

Report: `F:/SFX-Scan-Isolated-QA/window-ingestion-1790651345447822500/report.json`.

### Final implementation: concurrency plus bounded prefetch

After completing the four-run comparison, the final source (including serial first-session initialization and expanded prefetch) was tested twice against the same baseline database snapshot. No GPU benchmarks ran concurrently.

| Run | Total seconds | Discovery/metadata | Decode/resample/embedding | UCS classify | Vector flush |
| --- | --- | --- | --- | --- | --- |
| 1 | 88.885 | 4.528 | 81.069 | 0.125 | 0.563 |
| 2 | 88.757 | 4.164 | 81.102 | 0.137 | 0.595 |

Each run wrote all 240 vectors and 240 UCS classifications with zero failures. All saved vectors, labels, confidences, descriptions and keywords matched the serial baseline exactly. Source size/mtime signatures were unchanged. The timed method sections are nested instrumentation, not additive independent pipeline stages. Additional initialization/checkpoint/persistence work accounts for remaining wall time.

Compared with the warm baseline of 200.995 seconds, final processing took about 56% less time (about 2.26x throughput). It was also 28–38% faster than the window-concurrency-only runs. The measured long-file sample achieves about 2.70 files/s, not the required 11.574 files/s. Do not generalize that rate to a different duration/format distribution.

Report: `F:/SFX-Scan-Isolated-QA/window-ingestion-1790652072795992700/report.json`.

## Implementation and constraints

- Interactive runtimes default to serial. Scan runtimes request at most four window calls and use serial execution when CUDA is unavailable.
- Output order is preserved; only a bounded batch is admitted. Cancellation and search-priority callbacks stay on the owner thread. Workers drain on error/exit. The first inference initializes a session serially before concurrent calls.
- No CUDA Graphs are used. ONNX Runtime explicitly disallows multi-threaded Run on one session with CUDA Graphs: https://onnxruntime.ai/docs/execution-providers/CUDA-ExecutionProvider.html . Do not enable them on this path without redesign.
- The second change expands one-file prefetch eligibility from 16 MiB / 30 seconds / 32 MiB decoded to 64 MiB / 120 seconds / 64 MiB estimated interleaved float32 decoded. Over-limit files still decode synchronously. This is not a cap on total process memory; mono conversion, current audio and model allocations are additional.
- 75 focused regression tests passed, including new red/green coverage for bounded concurrency, exact ordered normalization, CPU/serial fallback, initialization, cancellation, error cleanup, argument validation and medium-size prefetch limits.
- Only this RTX 3060 setup was benchmarked. Other GPUs and long-running multi-library memory pressure need separate acceptance before broad deployment.

## Million-file target

One million files in 24 hours requires 11.574 files/s over the complete pipeline. At the previously inspected library distribution of 4.658655 windows/file it requires about 53.92 windows/s before other work. Short RAM inference now reaches that range, but the real directory test does not establish the complete-ingestion target. Network I/O, metadata, resampling, short-file scheduling and large-index scaling remain unvalidated at that scale. Do not advertise 24-hour completion from these results.

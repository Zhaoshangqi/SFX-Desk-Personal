# Bounded four-file decode prefetch

## Change and limits

Parallel CUDA scanning now defaults to four queued decode jobs instead of two. CPU and single-window operation remain at two; explicit depth overrides remain supported. The policy consults an existing session's actual providers when available, otherwise configured providers, without forcing model initialization. A session that subsequently falls back to CPU can retain four jobs for that scan; the next scan consults its actual provider.

Each queued job retains the existing 64 MiB source-size, 64 MiB estimated interleaved float32 input and 120-second duration guards. At most four jobs are queued, not an unbounded library-wide decode. These are per-input guards, not a 256 MiB total-process RSS guarantee: decoded mono output, current-file data, temporary arrays and model memory are additional. Oversized inputs retain synchronous fallback.

No model, precision, audio window, resampling, aggregation, search, source-audio or formal index changes. Source implementation only; F: v31 was not replaced.

## Real complete-ingestion comparison

240 files in Assault Weapons PART2, same source, fresh isolated database for each run. Four inference workers and group4 are identical on both sides. Runs are serialized without concurrent regression tests. Model hash verification is separately timed; process/UI startup and frontend refresh are excluded. Filesystem caches are not flushed.

| Decode queue | Complete ingestion | Prefetch wait/take |
| --- | ---: | ---: |
| 2 | 100.820 s | 38.698 s |
| 4 | 91.800 s | 34.135 s |
| 4 repeat | 92.336 s | 31.654 s |
| 2 repeat | 101.105 s | 42.436 s |

Average complete time decreases from 100.962 to 92.068 seconds (8.81% less time). This is a sample-specific full-ingestion result, not a universal throughput or million-file completion guarantee. All 240 files qualify for prefetch; the bottleneck was not fallback caused by size/duration guards. Timings inside ingestion overlap and must not be added together.

Report: `F:/SFX-Scan-Isolated-QA/window-ingestion-1790669455725521100/report.json`.

48 real short files in Cinematic Metal/barbell_bar: 2/4/4/2 queues take 4.011/1.463/1.439/1.486 seconds. The first run has initialization/cache costs and must not be used as an improvement claim. Warm comparison shows no measured regression, but is too small a sample to claim substantial short-file improvement.

Report: `F:/SFX-Scan-Isolated-QA/window-ingestion-1790669915198107600/report.json`.

All eight runs verify identical stored vector arrays, UCS labels/confidences, descriptions and keywords, and unchanged source size/mtime signatures. No formal jobs were paused or resumed by these tests; benchmark refuses to run alongside an active production scan.

## Regression evidence

Depth-four concurrency test failed before support was added. GPU depth-selection tests failed before automatic selection was added. Queue bounds, output order, source mutation, bad-file continuation, explicit override, cancellation and thread shutdown are covered. Targeted prefetch suite: 37 passed. Expanded suite result is recorded in the task plan after completion.

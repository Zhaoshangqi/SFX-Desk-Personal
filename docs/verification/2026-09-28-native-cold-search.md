# Native cold-search experiment

## Scope

Experimental, opt-in source path (`SFX_NATIVE_CPU_SESSION=1`). The formal launchers still select v25. No installed app was restarted, no production catalog was scanned or rewritten, and no resident service was added. Closing joins owned preparation threads.

The CPU bridge uses the existing Windows ONNX Runtime 1.23.2 DLL and validated prepared graphs. Other versions, unsupported execution mode or load failure retain the original loader fallback. Text preparation overlaps translation; translation encoder and decoder load concurrently with at most two additional workers. Scoring, model weights and exact retrieval policy are unchanged.

## Fresh-process measurements

Report: `.cache/cold-prepared-03b5b3d2/report.json`. Each sample starts a new Python child, with unique empty translation/text query caches and no warmup. Mode order alternates. Existing catalog/vector artifacts and OS filesystem caches remain. Timing starts inside the Python script: it excludes OS process creation, desktop startup, request queueing and UI rendering.

| Query | Serial ms | Native parallel ms |
| --- | ---: | ---: |
| 枪械 | 4539 | 2747 |
| 森林里的鸟叫 | 3869 | 3042 |
| 金属碰撞 | 3881 | 3096 |
| 雨滴打在金属屋顶上 | 4234 | 3212 |

All four full retained result snapshots match byte-for-byte, including IDs, order and scores. Every child loaded three prepared graphs and exited successfully. Improvement in this run is approximately 20–39%, not one-second startup or universal subsecond search.

Earlier two-lane experiment `.cache/cold-prepared-78b04e5b/report.json` was inconsistent (serial 4.46–41.08 seconds, native 3.33–6.83 seconds). The native bird query spent 2.08 seconds in snapshot capture, 0.77 seconds in keyword retrieval and 0.62 seconds in page preparation. These stage observations identify additional variability but do not establish its disk/OS cause. Do not discard slow samples when making a user-facing claim.

## Correctness and rejected alternatives

- `.cache/direct-bytes-5a649f04/report.json`: 20-query translations, embeddings and intermediate inference outputs matched the Python loader bit-for-bit.
- Direct ORT model-byte loading caused a native access violation and is not enabled.
- Disabling weight prepacking changed output bits and is not enabled.
- Python-only parallel construction did not consistently improve latency and is disabled by default; the text helper now requires the native experiment flag.
- Native session tests cover repeated inference, batch sizes, invalid input recovery, corrupt models, idempotent close and rejecting unsupported execution mode. Pair tests cover deterministic ordering, actual overlap, serial default, and joining/closing the successful peer after a load failure.
- `.cache/v26-regression.log`: 57 passed (translation, restart, guards, warmup-cache and loader coverage).
- `.cache/v26-lifecycle-rerun.log`: 36 passed after the final opt-in guard, including cancellation and warmup priority. The preceding run exposed two stale cancellation-test fixtures: the manually allocated service lacked its verification-cache field, and the translation mock rejected the new keyword argument before raising cancellation. Fixtures now model the actual API; cancellation assertions remain intact. These counts overlap and must not be summed as unique tests.

## Release decision

Not released. Keep v25 formal launchers unchanged until candidate packaging, packed-worker parity, lifecycle/GPU gates and packaged first-search measurements pass. This experiment is a measured improvement, not fulfillment of the one-second requirement. Next profiling should separate first-response model preparation from snapshot/member validation and page/history I/O, preserving identity checks and durable history semantics.

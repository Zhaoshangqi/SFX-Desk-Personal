# Owned ORT buffer: experimental, not released

## Findings and implementation

ORT 1.23.2 documents that direct model bytes and initializer storage must remain valid until session destruction: [official config contract](https://raw.githubusercontent.com/microsoft/onnxruntime/v1.23.2/include/onnxruntime/core/session/onnxruntime_session_options_config_keys.h). The older Python bytes experiment passed a local bytes variable without retaining it in the session wrapper. This is a plausible lifetime defect, not a confirmed crash diagnosis.

`NativeCpuSession` now supports `mapped=True`: the instance retains a copy-on-write mapping and its ctypes buffer, and releases both only after native session release, under the run/close lock. It keeps the same prepared model, prepacking, thread count and inference operations. Bad/empty files clean up; repeat close and run-after-close are tested. Models must remain immutable while in use, as required by the existing model-cache contract. The mapping never writes to the model file.

`SFX_NATIVE_MAPPED_MODELS=1` enables this source experiment on the existing version-gated native path. The default is **off**; `0` retains file loading. Native failure retains prepared Python/source-model fallback. Formal v27 is unchanged and does not contain this experiment. Do not advertise a new released version.

## Verification

- `.cache/owned-model-red.log`: four intended missing-argument failures; `.cache/owned-model-routing-red.log`: two missing-routing failures.
- `.cache/owned-model-gated-tests.log`: 26 passed using the actual GPU environment's ORT 1.23.2, with pytest imported from the general environment after runtime paths. Tests include bytewise native/file outputs, garbage collection before inference, empty/broken models, close cleanup, unsupported execution mode, routing opt-out/default and fallback.
- `.cache/direct-bytes-f1a139f7/report.json`: 20 descriptions; translations, text embeddings and 162 intermediate model-output batches all match exactly (`bitwiseEqual: true`).

| Session | File load | Owned mapping |
| --- | ---: | ---: |
| Translation encoder | 553 ms | 130 ms |
| Translation decoder | 920 ms | 256 ms |
| CLAP text | 1104 ms | 384 ms |

These loads are sequential file-then-mapped within the model-parity probe, not a randomized fresh-process launch comparison. Sum: 2577 versus 770 ms. They exclude first inference and do not establish overall search speed or physical cold-disk performance.

## End-to-end evidence retained

Four comparisons use separate processes, empty query caches, no model warmup and alternating order. OS/catalog caches remain. Times start inside the Python child and end at backend results, not parent launch or native UI rendering. Full retained-result snapshot hashes match in every pair.

| Query | Initial experiment file / mapped | Production-code repeat file / mapped |
| --- | --- | --- |
| 枪械 | 6.698 / 2.608 s | 4.293 / 4.826 s |
| 森林里的鸟叫 | 3.533 / 3.637 s | 3.002 / 2.472 s |
| 金属碰撞 | 3.593 / 2.334 s | 3.742 / 5.543 s |
| 雨滴打在金属屋顶上 | 3.460 / 3.150 s | 5.149 / 5.005 s |

Reports: `.cache/cold-prepared-0618c60c/report.json` and `.cache/cold-prepared-5b230de7/report.json`. The repeat contains history-stage delays of 674 and 1066 ms in mapped samples, plus variation in translation and other stages. This does not prove mapping caused or cured those delays. A later host snapshot is retained in `.cache/owned-model-host-snapshot.json`; it was not synchronized with the benchmarks and cannot explain them causally.

Catalog database mmap was separately tried and rejected: `.cache/cold-prepared-d223b6c2/report.json`; three of four total timings regressed. It is present only as a diagnostic mode in the benchmark script, not production catalog code.

## Decision

Keep the owned-buffer implementation opt-in, retain v27 launchers and package, and do not restart the user's application. Stable subsecond search remains unachieved. Next investigation should separate durable-history admission from catalog page reads without weakening history durability or presenting incomplete results as complete. The safety/parity progress is real; the full-search performance gate has not passed.

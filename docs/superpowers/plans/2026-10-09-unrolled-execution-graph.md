# Original-shape multi-window execution graph

User approves execution-architecture work and will perform the large complete-ingestion test. Keep model weights, full audio windows, float32 raw vector results, UCS and source immutability. No unsafe asynchronous provider teardown. No formal deployment until an independently verified candidate exists.

## Plan

- [x] Test immutable, independently named model branches and ordered window routing, tail handling and owner lifecycle.
- [x] Prepare independent2/4-window graphs, retaining each original single-window operation shape; validate original vectors and captured replay against current16-way calls.
- [x] Record failed performance gate: complete-ingestion smoke, packaging and deployment deferred because every tested configuration was slower than the current baseline.
- [x] Report package/test availability and explicit next boundary; no production database writes or automatic scan.

Two/four independent original graphs share immutable initializers. Split input and concatenate vectors only at graph boundaries. A captured session runs solely on one dedicated owner thread, fixed CUDA buffers, normal provider synchronization, bounded window batches and cancellation drain. Partial batches do not drop, duplicate or shorten real windows. Changes remain investigation tooling until validated; TensorRT-RTX runtime changes remain independent work.

Outcome and measured boundaries: see ../../scan-unrolled-execution-pilot-2026-10-09.md. Single-owner and bounded multi-owner candidates rejected. This is not proof of an absolute performance limit.

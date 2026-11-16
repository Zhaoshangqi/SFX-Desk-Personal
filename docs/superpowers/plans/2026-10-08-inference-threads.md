# Inference thread tuning

- Completed: compare unchanged two-thread ONNX sessions with one, four and eight threads using the same 240 local files and full ingestion. No stable gain; retain two threads.
- Completed: compare normal inference calls with thread-local input/output bindings using reversed order. Means 30.665 seconds normal and 30.597 seconds bound; no stable gain, retain normal calls.
- Completed: compare batch barriers with bounded rolling replenishment; preserve result order and cancellation cleanup, require bit-exact vectors and metadata/UCS parity. Reversed repeat shows essentially no gain.
- Completed: regression checks pass (292 tests). Integration and packaging deferred because none of the candidates has demonstrated a repeatable full-ingestion improvement. Production retained unchanged.

No model changes, shortened audio, reduced precision, source writes or production scan interruption. Benchmark checks live scan state before each run. Wall-time includes discovery, metadata, decoding, inference, UCS and persistence, not process/UI startup or separately measured model hashing.

Evidence: docs/scan-inference-validation-2026-10-08.md.

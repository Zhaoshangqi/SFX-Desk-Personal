# Cubic operator investigation

- Completed: confirm CPU Resize latency with standalone probes using the exact fixed dimensions and attributes extracted from the original model; about 17 ms per call.
- Completed: validate an isolated fixed-shape execution graph against CPU Resize, including float32 rounding and signed-zero boundary handling. 23 operator samples and 30 full model windows pass raw-bit parity; operator about .34-.36 ms on CUDA.
- Completed: compare complete ingestion in alternating order and verify vectors/metadata/UCS. Sixteen full scans pass parity; Resize-only gains repeat at 13.8%, Resize plus reflect-pad gains 20.3% and 27.6% on this local corpus.
- Completed: verify GPU graph capture works after removing CPU operators; serial cached-window diagnostic passes raw-bit parity but is not a full-ingestion claim.
- Deferred: production integration, compatibility fallback, wider-format/error testing and packaged-worker acceptance. This request is investigation; formal models, indexes and worker remain unchanged.

The model has one cubic align-corners Resize from [1,1,1001,64] to [1,1,1024,64], no antialiasing and width unchanged. Existing tracing recorded this on CPU with no intra-op worker activity. Trace durations are not CUDA kernel timings. No Nsight CLI was found on PATH; do not claim a native GPU timeline.

Use optional ONNX inspection dependencies in the existing .venv for graph preparation, then the existing .venv-gpu for actual CUDA verification. Derived graphs stay under .cache; source models/weights and live indexes are read-only. No nearest/linear interpolation, TF32, reduced precision, retraining or shortened audio.

Evidence: docs/scan-cubic-operator-validation-2026-10-08.md.

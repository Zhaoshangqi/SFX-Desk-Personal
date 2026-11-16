# Bounded ingestion pipeline implementation plan

Goal: improve full ingestion without changing model, audio coverage, exact vectors or search behavior. User approved profiling and logical pipeline optimization. No production data changes or automatic deployment in this task.

Architecture: retain one-file decode prefetch and four CUDA inference calls maximum. First move identical resampling into the prefetch stage, with cooperative cancellation before/after. Then test rolling inference admission against fixed batch barriers, retaining ordered outputs, owner-thread checkpoints and drain-on-error. Do not increase memory/concurrency limits blindly or alter model precision. Compare each candidate on the same real directory using isolated databases; reject regressions.

Tech: Python, soundfile/scipy, ONNX Runtime CUDA, SQLite, pytest.

- [x] Inspect current pipeline and attempt full baseline: first attempt aborted because production was concurrently indexing; no timing accepted.
- [x] Add failing tests for exact resampled prefetch and cancellation; implement audio helper and runtime wiring; run focused tests.
- [x] Add rolling admission regression tests, implement bounded scheduling, and run cancellation/error/ordering regressions.
- [x] Full A/B rejected prepared/rolling changes; retained two-file decode only. Final source 88.944 -> 70.099 s, exact vectors/UCS/metadata and source signatures passed. Production pause was verified; user notified to resume manually because native UI control remains unavailable.
- [x] Final focused regressions: 115 passed. Results and deployment boundary documented in docs/ingestion-pipeline-2026-09-29.md. Formal app and delivered patch remain unchanged; packaging/deployment deferred.

Files: src/sfx_model_kit/audio.py, runtime.py; tests/test_audio_prefetch.py, test_audio_window_concurrency.py; scripts/benchmark_window_ingestion.py instrumentation if needed; docs ingestion results.

Scope refinement completed: prepared/rolling changes were rejected. Retained two-file decode (maximum two decoders, each retains the 64 MiB eligibility bound) with original batch scheduling and preprocessing. Six new queue tests failed before implementation and passed afterward. Source runtime defaults to depth 2; formal deployment is deferred, not implicitly applied.

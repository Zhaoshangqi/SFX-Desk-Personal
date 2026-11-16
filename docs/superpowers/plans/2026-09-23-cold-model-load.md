# Cold model load implementation plan

Goal: reduce first exact Chinese search latency without resident workers or ranking changes.

Architecture: load optional precompiled CPU ORT graphs only when model, runtime, CPU and options match a preparation manifest; fall back to original ONNX on mismatch/failure. Move disposable query-cache writes into a bounded service-owned queue, drained/stopped during shutdown. Do not change audio/index persistence.

1. Complete: failing regressions reproduced for graph selection, bounded asynchronous writes and disposable flush policy.
2. Complete: guarded CPU graphs and joined, foreground-yielding cache writer; original model fallback retained.
3. Complete: 224 tests passed, 3 opt-in timing skips; full source snapshot parity and three packaged first-page parity comparisons; packaged GPU/corrupt-input/exact/progressive/lifecycle gates passed.
4. Complete: v25 formal launchers, v24 rollback copies, preserved data-location sidecar. Universal one-second launch/search remains unachieved; measured first-search and process creation are reported separately.

Files: prepared_sessions.py, deferred_cache.py, runtime.py, translation.py, desktop_service.py; focused tests and preparation/measurement scripts.

Constraints: E: only, no resident service, no restart of the user's app or scans, no ANN substitution, no source model mutation. OS-cold and native rendered timing must not be claimed from Python-only tests.

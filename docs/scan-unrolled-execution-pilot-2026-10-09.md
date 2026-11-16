# Original-shape multi-window execution investigation

## Decision

Do not package or deploy this candidate. Implementation and isolated verification are complete, but no tested configuration cleared the speed gate. Complete-ingestion tests were deliberately deferred after the model-only performance gate failed. The user should not spend a full-library scan on this rejected prototype. No production model, library, index or worker was modified.

This finding rejects this implementation, not all possible execution architectures and not an absolute speed limit. A compiled/native scheduling alternative would require an independent prototype and fresh full-flow verification before any speed claim or deployment.

## Implementation

`scripts/unrolled_audio_graph.py` duplicates two/four original single-window operation branches, sharing byte-identical original initializers. Original graph shapes within each branch remain unchanged. Only the input split and output concatenation have multi-window shapes. This is not tensor batching, shortened audio or reduced precision.

Each capture has a dedicated session-owning executor for initialization, inference and synchronized shutdown. Cancellation drains in-flight work before reentry. Tail windows use the original single-window engine without padding, duplication or omission. Production runtime is not connected to this research adapter.

`scripts/benchmark_unrolled_audio.py` verifies source/model hashes and ORT 1.23.2, refuses experiments during an active formal scan, and compares raw float32 bits against both the original model and the accepted fast model. CUDA graphs are warmed sequentially before bounded multi-owner replay. Source size and modification-time signatures are checked after inference. CPU tests verify initializer immutability, ordered 4+2+1 routing and cancellation drain.

## Measured model-only results

RTX 3060 12 GiB. Other applications remained running; paired ABBA measurements reduce but do not eliminate external load variation. These are warmed model inference times including transfers and submission, not discovery, metadata, UCS, storage or native UI ingestion. Baseline uses original-shape accepted inference with up to sixteen concurrent calls. Each timing pass repeats the same ordered windows three times.

Thirty local real files produced 258 complete original-policy model windows; three synthetic windows brought the test to 261. Original, accepted, normal, reversed and cancellation/reentry outputs were bit-identical. No activation/window was shortened.

| Branches | Capture | Baseline mean per 783 windows | Candidate mean | Candidate elapsed increase |
| --- | --- | --- | --- | --- |
| 2 | No | 6.169 s | 7.936 s | 28.65% |
| 2 | Yes | 6.159 s | 7.528 s | 22.23% |
| 4 | No | 6.166 s | 7.943 s | 28.84% |
| 4 | Yes | 6.188 s | 7.534 s | 21.75% |

Increasing capture owners did not recover the loss. Ten real files plus three synthetic windows yielded 33 windows, repeated three times per timing pass:

| Owners | Branches per owner | Candidate elapsed increase |
| --- | --- | --- |
| 2 | 2 | 15.98% |
| 2 | 4 | 20.24% |
| 4 | 2 | 17.43% |
| 4 | 4 | 22.71% |

All completed configurations remained raw-bit exact, cancellation/reentry passed, and verification processes exited with code zero. An initial simultaneous first-capture experiment failed with CUDA error 900 and CUBLAS execution failure; serial first-capture warmup removed that failure in subsequent tests. This does not establish production soak stability, and experimental code never entered the formal worker.

Reports: `.cache/unrolled-execution-20261009/verification.json`, `verification-files10-owners2.json`, `verification-files10-owners4.json`; prepared graph hashes are in the adjacent `manifest.json`.

Twenty-five CPU research tests passed. Production-version focused scan/session regressions plus owner tests: 62 passed, 6 skipped because ONNX graph-building is absent in the GPU environment. Real graph parity was tested separately on the GPU, not inferred from skipped graph-building tests.

Formal worker SHA256 remained `4830a92fcd395ab30d8b8d71f88da41a5a57abee9100bd001bcbaa03c78d0327` before and after the investigation. No installer, patch or production replacement was produced.

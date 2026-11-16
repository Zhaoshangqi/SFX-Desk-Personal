# v21 exact translation math

## Investigation and implementation

`.cache/v21-translation-profile.log` shows a 457 ms sampled translation: 268 ms in scalar exponent iteration, 97 ms in ONNX calls. An initial profiling invocation supplied the translation subdirectory rather than the model root and failed read-only; the corrected invocation produced this profile.

The new Rust DLL loops over float32 differences, promotes each to float64 and calls Windows UCRT `exp`, matching Python's scalar math route. NumPy's original sequential float64 cumulative sum, Python math.log, float32 output, four-beam scoring and stopping rules remain unchanged. No approximate exponential, reduced beam width, changed model or reduced search candidate set is used.

The loader uses an absolute bundled path, checks deterministic values against Python math.exp before enabling the DLL, and falls back to the original scalar loop when absent or mismatched. The pure decoder remains artifact-independent and accepts the optional exponent implementation as an argument. Translation cache identity is unchanged because numerical output must remain identical.

Build with `scripts/build-exact-math.ps1` before native parity tests; `scripts/build-gpu-worker.ps1` also builds and packages the DLL. Do not rebuild this development DLL while a test process has loaded it: the first package build hit Windows LNK1104 while tests were still running. That failed log is retained at `.cache/v21-worker-build.log`; build was retried only after tests exited, without touching the user app.

## Correctness

- `.cache/v21-math-test.log`: initial 88 native exponent/pure beam tests passed.
- `.cache/v21-tests.log`: expanded 147 tests passed, including exponent bits, dense beam probability bits, absent/mismatched component fallback, translation, service and retrieval integration.
- `.cache/exact-search-9d68c250/report.json` versus v20 `.cache/exact-search-63a2f7bc/report.json`: all 20 complete focused snapshot fingerprints match, covering every retained ID, order, fused, keyword and semantic score bit, not only the visible page.

## Timing boundaries

20 Chinese queries, 222515 eligible candidates, complete focused search, fresh per-run translation and embedding caches, model/index warmup measured separately, existing isolated real-catalog copy. Native exact math was active. No production database or source audio changes. Source backend timings exclude native UI and IPC; OS caches were not flushed.

Fresh query times: 483–715 ms, upper median 617 ms. Repeated queries: 321–690 ms, upper median 375 ms. Mean translation-stage time changed from 418.04 ms in the v20 sample to 140.97 ms. This is a finite local sample, not a guarantee for arbitrary text, cold application startup, other hardware or unlimited library growth. Repeat-time variation must not be attributed solely to the translation change because repeated translations are cached.

The v20 desktop frontend is reused unchanged: complete search remains the default, no new approximate choice is exposed. Package gates and promotion evidence follow separately; source timings do not constitute native UI acceptance.

## Release evidence

- `portable-candidates/exact-translation-20260923-v21/SFX Desk Personal`: staged release; same desktop binary as v20, new worker and bundled exact-math DLL.
- `.cache/v21-worker-build-retry.log`: successful build after the test process released its DLL.
- `.cache/v21-package-parity.log`: all 27 checked Python modules match source, including translation, pure beam decoder and native loader.
- `.cache/progressive-package-qa-0dd9a4dae6/report.json`: full/progressive parity and policy compatibility passed, clean exit.
- `.cache/gpu-worker-qa-3892597f01/report.json`: actual CUDA audio inference, bad-file skipping, `exactTranslationMath: true`, and packaged Chinese search passed. Translation output was `The glass is broken`; worker exited zero.
- `.cache/v21-release/manifest.json`: 381 file hashes, including the native DLL. Previous launchers backed up alongside it.
- Both project launchers now point to v21. Data-location sidecar unchanged. No user process restarted, no production rescan or index rewrite. Normal restart through the project launcher is required.

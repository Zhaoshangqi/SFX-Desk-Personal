# Exact translation-loop optimization

User requirement: reduce full-search latency without approximate recall or changed rankings.

1. Complete: profile translation; 268 ms of a 457 ms sampled translation was scalar exponent iteration, versus 97 ms in ONNX calls.
2. Complete: compile a small Windows UCRT exp loop; preserve float32 differences, float64 results, original sequential cumsum and math.log, beam width and stop rules. Keep the original pure decoder as oracle and automatic fallback.
3. Complete: verify exponent and beam-score bits, missing/mismatched DLL fallback, real-catalog complete snapshot hashes and first-query timing.
4. Complete: package the component, assert actual activation in the packaged worker, verify GPU and corrupt-file handling, promote v21 without touching the running user app or production catalog.

Do not change translation model/cache identity because the exact same arithmetic function/order is required. The native loader verifies a deterministic exp sample against Python math.exp before enabling it. Any load or calibration mismatch falls back to original scalar math. No NumPy approximate exp or GPU floating-point substitution is used.

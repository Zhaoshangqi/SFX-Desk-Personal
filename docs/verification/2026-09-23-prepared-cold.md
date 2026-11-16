# v25 first-query work

## Boundaries

The user requires full process exit on window close. No resident service, scheduled preload, model residency after close, changed ranking, ANN substitution, or production index modification is introduced. The desktop executable/UI is unchanged from v24; the worker is rebuilt.

## Changes

- Optional CPU-only precompiled ORT graphs, generated into the isolated candidate. Binding includes absolute file identities (device/inode/size/mtime/ctime), runtime version, host, processor and thread/execution/optimization options. Files are local immutable acceleration artifacts, not a substitute for original model validation. Movement, ordinary file modification, hardware/runtime mismatch, missing/corrupt binding or graph load failure falls back to original ONNX. This is identity-based local cache validation, not a cryptographic authenticity claim. Other computers remain functional via fallback but do not inherit this machine's prepared-load benefit.
- Translation/text embedding cache writes are bounded (32 queued operations, 4 MiB queued payloads), yield while foreground searches are active, and have immediate bounded read-your-writes behavior. Shutdown stops admission, drains and joins the owned writer. No worker survives process exit.
- Disposable RestartCache databases no longer force synchronous physical disk flush. Invalid/truncated cache payloads remain misses under existing SHA256 validation. Main library/index/history persistence and history FULL synchronous durability are unchanged.

## Evidence so far

- Live diagnostic that triggered work: backend 11356 ms; translation 5624, encoding 4170, vectors 865. Sampled translation stack is session construction; sampled encoding stack is optional cache write. Samples alone do not allocate all encoding time to writes.
- Initial regression found asynchronous read-your-writes incompatibility and was corrected; final regression: 224 passed, 3 opt-in performance tests skipped, `.cache/v25-regression-final.log`.
- Final source fresh-process four-query run `.cache/cold-prepared-0d3e1f05/report.json`: 3821–4316 ms from Python script start to backend result, with freshly empty query caches, no model warmup. All full snapshot hashes match the same source running original ONNX. The original-path comparator in this final run also uses the new disposable-cache flush policy; it is not an unmodified v24 baseline. Earlier runs showed filesystem latency variability. Native window rendering and OS-cold disks were not measured.
- Preparation artifacts are 3 CPU models, not changed model weights or query-specific ranking patches. All four first-query probes confirmed the prepared files were actually loaded.

## Release gates

- 29 packed source modules match current code (`.cache/v25-package-parity.log`). Desktop binary unchanged; GPU worker rebuilt. Initial build attempt encountered the known DLL-in-use linker failure while tests owned the DLL; tests completed, then serial rebuild succeeded.
- Progressive/exact gate: `.cache/progressive-package-qa-4feb0d70c2/report.json`; GPU plus corrupt-input skip and clean exit gate: `.cache/gpu-worker-qa-3f6cf2eea5/report.json`. Both passed.
- Packaged first-query reports: `.cache/packaged-first-7c405bd2/report.json`, `.cache/packaged-first-571a3b3f/report.json`, `.cache/packaged-first-b133963c/report.json`. Three different query pairs return identical first 200 IDs, order and score fields; all owned workers exit 0.
- Packaged first backend timings: v25 4592/5914/3517 ms, v24 18352/3652/6748 ms. The reversed second pair favors the old version, so improvement is NOT uniform and filesystem/catalog cache/order effects remain. Repeats in v25: 341/311/324 ms. Do not compare these repeats to first-query UX.
- Last pair separately measured subprocess creation: old 11389 ms, new 11976 ms. Full Python-controlled launch-to-response: old 19344 ms, new 15935 ms. That overhead precedes the search and is not established as native desktop window time. Read-only boot snapshots found the worker serving by the first post-spawn sample. This does NOT prove one-second native startup or universal subsecond search.
- Both formal launchers point to `prepared-cold-20260923-v25`; v24 launcher backups are in `.cache/v25-release`. No user app was restarted and production data/index were not rescanned or rewritten. Opening an already-running single-instance app may still show the old worker; the user must close/reopen normally to load v25.

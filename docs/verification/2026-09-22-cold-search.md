# Cold-search continuation

Status: v13 source and packaged acceptance completed; both official launchers select v13. No production process restart, scan resume or catalog rebuild. Previous v12 package and launcher backups retained.

## Contracts

- Preserve complete result membership, scores, tie ordering, history and export semantics.
- Cold scope discovery may inspect at most 800 mapping rows per unknown active generation, only for broad scopes and at most 64 unknown generations. Misses use the original indexed lookup. No vector files are opened by the probe.
- Snapshot conversion uses a structured iterator with 8192-row cancellation boundaries rather than four full-size Python column lists. Sized iterable inputs remain supported.
- Text restart caching is optional and exact-batch. It must not bypass normal model verification, initialize a text session on a cache hit, or reuse vectors across observed model/tokenizer/configuration changes. Corrupt/unavailable caches fall back to inference.
- Identity restart caching is bound to the pinned catalog, trusted identity revision and schema, with integrity validation, bounded storage and conservative invalidation. Explicit clear disables persistence for that instance. Requests below 4096 IDs do not load the disk cache; writes require successful memory publication and at least doubling retained rows within the same revision.

## Current evidence

`tests/test_service_restart_wiring.py` first failed because the desktop model constructor did not receive `text_cache_path`; after wiring, the focused source run passed 62 tests, including real CPU CLAP/UCS runtime tests, text-cache tests, model verification, snapshot conversion and cold scope tests. Log: `.cache/cold-v13-focused.log`.

Scope-probe-only five-run interleaved medians on the isolated current catalog:

| Scope | Original | Bounded probe |
|---|---:|---:|
| Full | 188.77 ms | 2.275 ms |
| Small | 0.0489 ms | 0.0517 ms |
| Middle quarter | 43.72 ms | 45.77 ms |

Report: `.cache/cold-vector-scope-v13-bounded.json`. A prior full-generation probe was rejected because it regressed the middle-quarter case. These are discovery-component timings, not desktop startup or full-search latency.

The retained-cache diagnostic attributed 850 ms of one fresh-process search to identity signature capture. The retained/empty comparison was one ordered pair under uncontrolled OS cache/load and is not a release speedup claim. Source snapshot, full result-byte parity and history checks are documented in `.cache/current-restart-diagnostic-20260922/audit.md`.

## Restart cache measurements and review

Two fresh Python processes using the read-only v12 model files returned byte-identical embeddings. On frozen final source, single text measured 4648 ms on first inference/write versus 3.32 ms on disk hit; three-text batch 1569 ms versus 2.65 ms. The second process created zero text ONNX sessions and zero tokenizers. Report: `.cache/text-embedding-restart-final-a648fe52f696/report.json`. An earlier run measured 1558/4.42 ms for single text, illustrating uncontrolled cold-path timing variability. Neither run measures desktop launch latency.

Two identity-cache instances, one process, same read-only pinned 238,395-row fixture: first capture/save 1233 ms, including 812.5 ms raw signature capture and 274.5 ms persistence; second instance 227.4 ms including 22.0 ms cache loading and no signature recapture. Bytes matched exactly. Report: `.cache/identity-restart-current-20260922/report.json`. First-use persistence has a real cost; this is not a free first-search acceleration or a whole-app benchmark.

Independent review found and corrected opposite lock acquisition order in identity publication, and background yielding while holding the text inference lock. Regression tests reproduce the unsafe cases. Retained identity payload is bounded to 80 MiB, not total process peak memory; packing/SQLite can allocate temporary memory. Cancellation is checked between bounded units, but an already executing native inference or final SQLite write is not instantly interruptible.

## Remaining gates

Identity/service integration and independent review completed. Final targeted regression: 164 passed (`.cache/cold-v13-final-regression.log`); an earlier overlapping service suite passed 80 tests. These are targeted suites, not a claim that every repository test passes.

The first four-process service acceptance attempt stopped in its third process because fixture history did not drain in 10 seconds. All five searches reached before the stop had complete v12-oracle row-byte parity, but this run is NOT accepted as a clean release measurement. The first snapshot timing was unexpectedly high while other regression jobs ran; the second process was mainly slow in lexical work (6536 ms), and the third process snapshot was 266 ms but history/page timing was high. Evidence: `.cache/scalable-service-current-repeat-20260922/current/cold-v13-acceptance`.

A follow-up instrumented service run confirmed identical identity binding before/after initialization/close, a 222,262-row disk hit, zero signature recaptures/writes, no SQLite guard violations, full result parity and a 51 ms successful history drain. The original deferred history event is committed. This rules out the suspected every-restart identity invalidation in this fixture, but does not establish the earlier stall's exact cause without thread/lock evidence. Diagnostic: `current/cold-v13-identity-diagnostic` beneath the same measurement root.

Controlled sequential repeat: four fresh processes, two saved English queries, eight full v12-oracle byte-parity searches with all history drains successful. First searches: 1000.72/1003.00/998.61/998.24 ms; following searches: 651.76/913.41/616.97/635.29 ms. Report: `.cache/scalable-service-current-repeat-20260922/current/cold-v13-acceptance-repeat/report.json`. Existing restart caches retained; model/translation/IPC/UI excluded; OS cache uncontrolled. This is acceptance with timing, not a paired v12 speedup ratio.

## Packaged acceptance and promotion

- Package: `portable-candidates/cold-search-20260922-v13/SFX Desk Personal`.
- GPU worker build exited successfully: `.cache/cold-v13-worker-build.log`.
- Eleven packaged code modules match the tested current source: `scripts/verify_cold_search_package.py`.
- Packaged search-tree verification passed all checks over three processes, including complete ordered results, refinement, restart, durable deletion and unchanged fixture catalog: `.cache/search-tree-verifier-7f067f71-fe29-4331-bbb1-3b5484c5566b/report.json`.
- GPU verification passed actual CUDA execution, two vector/UCS writes, one corrupt-file skip, semantic search and clean exit: `.cache/gpu-worker-qa-eb7738fec0/report.json`.
- Desktop executable SHA256: `9F6A7543280724444BB12DBF15FD7DE4E631165F65DA2077F2B4C0353FD2EF79`; unchanged v12 frontend/models reused.
- Worker SHA256: `43EB38E930588CAEB41E4A6AF7E4A1DEF7EBE65EF9F619C19180789627C9DFDC`.
- All 340 candidate files hashed; previous launchers backed up in `.cache/cold-v13-release`. Both official launchers promoted after acceptance; data-location remains the existing personal data root.

This is the local upgrade package, not a newly validated clean cross-machine distribution. Native UI latency and audition remain unverified. ANN remains disabled and is not part of this release. No constant-time or immediate first-ever-query guarantee.

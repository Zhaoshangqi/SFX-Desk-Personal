# Progressive search v14 verification

## Scope and implementation

The four approved work items are integrated: nonblocking long-tail diagnostics, independent catalog/model startup lanes, provisional first-page delivery, and background per-generation ANN preview indexing. No production process was restarted, no production scan resumed, and no original index/model was rewritten during verification.

- Search diagnostics now use one bounded asynchronous writer and a bounded watchdog. Slow-stage samples include trusted Python module/function/line locations, not query strings, file paths, locals or native-stack/root-cause claims. A blocked log sink cannot hold the foreground response. The previous intermittent history timeout remains unproven as a historical root cause.
- Catalog and model warmup run independently. `prepare_text()` explicitly initializes lazy tokenizer/session even when the fixed warmup query has a persistent embedding-cache hit. Model verification and cancellation checkpoints are retained; native initialization is not forcibly preemptible.
- Optional `progress_id` plus control-lane `search_progress` exposes at most 200 provisional records. Version/lease/TTL/owner checks prevent stale updates. Polling is capability-gated and serial at 250 ms. Previews are read-only, do not audition, create no snapshots/history, and cannot drive full-result export, refinement or paging. The final exact response replaces them.
- ANN has its own background worker/vector cache, immutable per-generation artifacts and revision/stat checks. It never builds or full-hashes in foreground. Missing, stale, invalid or unavailable acceleration falls back to normal exact search. The existing authoritative CandidateIndex quality gate is unchanged: this separate preview API is explicitly uncertified.
- Service preview budget is 1024 candidates, UI limit 200. Approximate preview is used only for neutral relevance ordering without an explicit retrieval policy; other searches can show the exact sorted first page during snapshot finalization. Complete exact ranking/count/history/export remains authoritative and still scales with library size.

## Regression evidence

- Integrated initial backend suite: 91 passed, then 97 passed after additional candidate tests (`.cache/progressive-final-tests.log`).
- Broader service/history/lexical/warmup/candidate/restart regression: 160 passed, 3 skipped (`.cache/progressive-regression.log`). Skips are not passes.
- Progress registry/service/scheduler regression: 187 passed (`.cache/progressive-scheduler.log`, overlapping focused suites).
- UI progressive/polling/lifecycle tests: 25 passed (`.cache/progressive-ui-tests.log`). Separate agent health-label checks also passed. Existing translator doubles were updated to accept the already-supported verification-cache parameter; obsolete pre-filter cancellation assertion now guards vector search, retaining verification reuse assertions.
- Review found a SQLite preview-hydration error could abort optional preview/final search. The regression failed with OperationalError, then production handling was amended to degrade gracefully while propagating RequestCancelled (`.cache/progressive-hydration-red.log`).
- TypeScript/Vite build passed; Rust release build passed with a linker informational warning (`.cache/progressive-desktop-build.log`, `.cache/progressive-rust-build.log`). No native UI or audition acceptance is inferred.

## Real isolated catalog experiment

Inputs: existing read-only isolated 238,395-file catalog with six active vector generations and twenty saved English CLAP query vectors. No production database connection, model inference, Chinese translation, IPC or UI. OS pages are not cold. Reports and driver are retained under `.cache/ann-preview-238k-20260922` and `.cache/measure_ann_preview_238k.py`.

Initial 4096-candidate native index build/publication took 78.119 seconds; verified reopen 4.237 seconds; artifacts 555,360,659 bytes. Median preview 109.256 ms was close to the warm exact-top200 median 118.115 ms; some queries were slower. This is not evidence of a broad end-to-end speedup.

The 1024-candidate follow-up used the same artifacts. Preview range 35.161–43.534 ms, mean 39.283 ms; measured recall@200 mean 99.65%, minimum 98%. Exact component measurements varied with machine load. These twenty queries are not representative certification. Float32 reranking can differ by about 1.8e-7 from full-matrix dot products; final exact results do not use preview scores. Restricted scopes may return fewer provisional rows. Small unindexed deltas are exact-scored only within the bounded budget; otherwise preview misses safely.

The initial build cost and approximately 530 MiB extra cache are separate from query time. Once artifacts exist they reopen in background; until ready the application uses normal exact search. Growing catalogs require incremental background work. No constant-time full-result or first-ever-query guarantee is made.

The integrated isolated service was also measured, not just the ANN component: four actual hybrid searches (armor/sword ringing, repeated) published candidate first pages in 219–256 ms and completed in 791–1278 ms. All four complete snapshots matched saved oracle bytes and drained history successfully. Evidence: `.cache/progressive-first-page-f04dabd5/report.json`. This uses saved English embeddings, warm ANN artifacts and retained restart caches; model/translation/IPC/paint are excluded. Frontend polling can add up to roughly 250 ms before receipt, plus rendering. It is evidence of earlier provisional delivery, not faster final completion or native application latency.

A separate four-process exact finalizing-preview run passed all eight complete snapshot parity checks and history drains: `.cache/scalable-service-current-repeat-20260922/current/progressive-v14-acceptance-71e18d0c/report.json`. First calls 1194–1392 ms, following calls 815–1071 ms under the observed load. This is not a paired benchmark against v13. Final-source reruns are recorded in the release gate below.

Independent review identified and corrected three additional acceleration risks before packaging: default delta retention is now at most 512 rows for the 1024 service budget; dependency checks precede mapping/hash work and failures back off for 30 seconds; mapping loading/validation uses 4096-row chunks with foreground-priority/cancellation checkpoints. Candidate/manager regression: 82 passed. Cache creation is capped by a conservative 8 GiB reservation guard; existing artifacts are retained, not automatically deleted. A crash-left build marker prevents new builds until an operator verifies/removes that marker; complete search still works.

Final-source service parity repeat: all eight complete snapshots/history drains passed (`progressive-v14-acceptance-b8f001e4/report.json` beneath the same isolated measurement group). Final-source integrated ANN repeat: four complete oracle-parity searches and provisional publication passed (`.cache/progressive-first-page-6b130265/report.json`). Results vary with host load; use the recorded phase timings, not a claimed universal speedup.

Real CPU text preparation check passed (`.cache/text-preparation-cb9e1d7bed/report.json`): a 4.68 ms persistent-cache hit left both native resources uninitialized; explicit preparation initialized them in 2417 ms, then an uncached query took 728 ms. This is two runtimes in one process with isolated cache, not cold-OS/app timing, and does not imply preparation/inference cost disappears.

Final integrated source regressions: 92 passed (`.cache/progressive-release-regression.log`); separately startup 9 passed and progress/service/startup 30 passed. The broader UI run was 105 passed/3 failed under unchanged 5-second limits (`.cache/progressive-ui-regression.log`): all three failing cases passed isolated unchanged reruns, and the two search-tree cases passed sequentially together. This suggests timeout/contamination but does not prove absence of performance regression; do not call the full UI suite green.

## Release gate

Completed package gates:

- Fresh desktop and GPU worker: `portable-candidates/progressive-search-20260922-v14/SFX Desk Personal`. Twenty packaged modules match tested source (`.cache/progressive-package-parity.log`). USearch native extension and distribution/license metadata are bundled.
- Frozen worker native ANN build/open/query and progressive protocol passed on 5000 synthetic rows; both candidate and finalizing publications occurred, final 4999-row count and first-page exact equality held, clean EOF exit. `.cache/progressive-package-qa-494b96aff4/report.json`. The first verifier attempt failed before worker launch because its synthetic database had not been seeded; the verifier was corrected to create the initial schema and rerun.
- Packaged search-tree/history passed three-process restart, complete ordering, durable deletion, full-parent refinement and unchanged fixture catalog: `.cache/search-tree-verifier-e7d8108e-82e8-4236-a65f-dc509aeaece0/report.json`.
- Packaged GPU check passed actual CUDA provider use, two audio-vector/UCS writes, one corrupt-file skip, semantic search and normal exit: `.cache/gpu-worker-qa-d844171924/report.json`.
- Final ANN/service regression: 39 passed (`.cache/progressive-ann-final.log`).
- Desktop SHA256 `0BBC86380BE22275EF7F68F10FC2E5BFD89564149DF6655A677C7C12FB00BD9B`.
- Worker SHA256 `11EF3255467E1BCAC8FF5B70B7543E204B122F001D2ACC136CBBCB21F81CD99B`.
- Full package hashes and previous v13 launchers retained in `.cache/progressive-v14-release`; v13 package remains for rollback. Both official launchers now point to v14. Existing data-location sidecar remains unchanged.

This is a local upgrade, not a newly validated clean cross-machine distribution. No production app restart or native UI/audition acceptance was performed. Next normal launch uses the accepted package. The full UI-suite timeout caveat above remains recorded; no universal constant-time, zero-wait or all-stalls-fixed claim.

# Complete browse catalog read optimization

Parent: `2026-09-08-full-fidelity.md`, R2B. The previous goal turn was **progress**: result-column UI and true owner scheduling changed production code, actual packages and evidence. R2 remains active; R0–R9 and all 57 acceptance rows stay in scope. No desktop/DAW/browser control or original installation/index/audio writes; no installations. All new outputs remain on E:. Keep the accepted0400 and earlier packages unchanged.

## Evidence and design

Fresh current-source cProfile against the existing isolated 157738-file / 157518-vector QA catalog shows warm empty browse at 889ms with profiling: 308ms in sorting-field dict updates backed by 316 SQL batches, 154ms snapshot preparation, 121ms sorting and 103ms identity capture. First calls are much slower because this is a new process with uncontrolled OS page state; these are attribution samples, not p95 or original-app comparisons. Semantic warm-new queries spend about 568–594ms in text ONNX inference; this change does not claim to remove that cost.

Choose one same-transaction catalog read for root empty browse with name/default or duration sort. Include only the required sort field in the initial candidate SELECT, collect in bounded fetch batches with cancellation checkpoints, and reuse that map for sorting. Preserve Python Unicode casefold and ID tie breaking, unknown-duration-last ordering, complete results and existing publication/identity checks. Do not push incompatible SQLite NOCASE ordering into the public contract.

Rejected alternatives: caching mutable sort metadata across transactions introduces invalidation and memory complexity; eagerly fetching all sort metadata for keyword/semantic queries or narrow parent scopes regresses small searches; truncating to the visible page breaks full-result refinement. Those paths keep their existing lazy matched-only metadata loads. Random root browse needs no extra field. No schema, model, rank, threshold or scope changes.

## Steps

| Step | Status | Evidence |
|---|---|---|
| Capture current profile and baseline | completed | Current keyword/semantic attribution and `reports/search-benchmark-2026-09-09-041303.json` capture 183 service samples. Scope-harness audit remains a separate review dependency |
| Test single-read browse invariants | completed | Initial31-case run:24 expected structural/cancellation failures,7 existing semantic invariants pass; `.cache/browse-catalog-read-red.log`,753.39s including slow fixture initialization |
| Reuse bounded same-transaction sort fields | completed | Root empty name/default/duration browse reads500-row batches in one SELECT and reuses metadata;31 initial tests green plus the independent-review extra ID-scan guard1test green |
| Review and compare complete results | completed | No reviewed productionP1/P2; newbrowse32 and existing search/sort/locking/publication/cancellation36 pass. Paired6-family complete initial snapshots and321-call guarded scope matrix pass; full broader model/quality/manual gates are not implied |
| Package and record remaining gates | completed | Fresh0445 App/Worker and actual model/crop/reference/tree/owner checks pass;254 source/297 package manifests and acceptance receipt recorded, final guard81 tests pass, README promotes only this increment; full goal and manual gates remain open |

## Implementation and verification files

- Production: `src/sfx_model_kit/desktop_service.py` candidate collection and sort-field reuse only.
- Tests: `tests/test_browse_catalog_read.py`, reusing existing service/catalog fixtures; existing `test_search_performance.py`, search/cancellation/scope/identity/tree suites remain intact.
- Performance: existing `scripts/benchmark_search.py`, `benchmark_identity_paired.py`, and vetted `benchmark_search_scopes.py`; no concurrent builds/tests during timed service comparisons. Parent controls heavy runs; independent audit/review is read-only/lightweight.
- Record phase transitions and exact before/after source/package identities. Do not sum overlapping subsets or equate current-source profiling with actual native-window responsiveness.

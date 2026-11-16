# Keyword refinement semantics and stable parent ranking

Parent: `2026-09-08-full-fidelity.md`, QF-01/QF-03 under R2. Previous turn is progress: fixed59-case evidence and verified original resource analysis identify these production differences. All57 rows/R0–R9 stay in scope. No desktop/browser/DAW/clipboard/OLE, original-app execution, original index/audio writes, installation, C: output or package overwrites.

## Approved behavior and design

For a keyword-mode query with a complete parent snapshot, independently implement the observed client-refinement language from `../../verification/2026-09-09-search-query-fidelity-audit.md`. Required groups combine with AND; OR/comma and shallow parentheses make alternatives; leading minus excludes alternatives; phrases and explicit single trailing prefixes are supported; curly quotes normalize; bare audio-extension atoms are ignored. It is not recursive SQL/Boolean syntax. Empty input preserves the eligible parent; nonempty input without positive atoms yields no matches. Reject over1024 characters explicitly, never silently discard words beyond32. Original resources remain data, never copied/executed.

Match original explicit filename/sm/UCS fields, camel/acronym word tokens and specified substring cases; arbitrary filesystem paths, vendor and collection are not implicitly included. Imported `metadata_json` contains original fields, so project exactly those fields plus live filename. For independently indexed records without original fields, use a named native fallback of current description/keywords/UCS category/subcategory, never path. Do not silently substitute generic `search_text` or a whole metadata JSON blob. Record the projection policy/version and include inherited score/retrieval provenance in each new child snapshot. Current annotate only changes favorite/tags, so it does not require a new metadata-edit precedence rule; future rich metadata editing must update projection inputs explicitly.

Read only eligible full-parent IDs in bounded batches within the existing pinned catalog transaction and cancellation checkpoints. Pure keyword refinement must not run FTS, CLAP, translation, personalization or a new semantic gate. Preserve parent order and all score components; explicit name/duration/random display sort may change order without recomputing score provenance. Keep full member signatures, binding, fail-closed expiry and tree persistence. Root keyword/semantic/hybrid behavior and existing stored snapshots remain unchanged.

Chosen approach: a pure independent parser/matcher plus one scoped service path reusing existing snapshot publication, sort and identity machinery. Rejected: running reference JS, applying FTS approximations, filtering only50 visible rows, passing operators to CLAP, or adding a global schema/cache before measuring the actual full-parent cost. Measure real157738 parent filtering before promoting; if the full read is too costly, improve without shrinking membership.

## Steps

| Step | Status | Evidence |
|---|---|---|
| Freeze refinement and metadata contract | completed | Original26 resource hashes and QF-01/QF-03 audit; current service/options/snapshots/tree contracts rechecked |
| Write failing parser and service tests | completed | Parser359 red then green; service6 expected failures/1 existing root invariant pass; UI missing-component/provenance failures and corrected real-button grammar test red |
| Implement service and UI semantics | completed | Dedicated bounded pinned-parent route, inherited rows/signatures, durable provenance and contextual UI. Initial backend120/frontend802 passed. Review fixes preserve C1 query distinctions through request/tree storage, carry external reference identity and show inherited gate/personalization; focused final4 passed, UI implementer reports36 focused/812 full plus typecheck |
| Review and measure real-scale behavior | in_progress | Independent review6 findings closed at recorded hashes. Benchmark tests8 passed. Broader pre-title-fix run431 passed/one known failure; final focused4 cover that correction. Final parent-observed frontend812 plus typecheck passed. All heavy suites terminated before initial full-parent1-sample diagnostic; performance acceptance remains open |
| Package and record full-goal gates | pending | Fresh side-by-side candidate only if implemented behavior/performance verified; retain old0445 and all manual/full-goal gaps |

## Work allocation

- Parser implementer: only `src/sfx_model_kit/keyword_refinement.py`, `tests/test_keyword_refinement.py`; pure tests only, no heavy benchmarks.
- Parent: `desktop_service.py`, service integration tests, typed response/contextual UI tests and wiring, real-scale performance, final package/receipts.
- Independent reviewer: read-only review report after integration. No other writer changes these owned files concurrently.

QF-02 ancestor semantic context, QF-04 separate include/exclude controls and observed sound-word translation defects remain next production work, not removed requirements. No model weight, root FTS language, native threshold formula or original quality parity is claimed by this increment.

## Measured latency issue

Initial full semantic-parent diagnostic completed with all157518 available active-vector IDs and exact retained bytes/provenance; source/clone/model/code unchanged. One warm observation per query was approximately10.8-11.1s for text refinements and6.5-6.7s for no-positive/blank queries. Profiling confirmed repeated metadata materialization/parsing/projection and tokenization as the route's cost. First short-circuits passed378 tests and an exact-hash full-parent diagnostic, with single warm observations approximately7.0-7.9s text and2.9-3.1s no-positive/blank. A second covering-index optimization preserves live sort/filter columns only when consumed; its5 targeted tests passed and the new diagnostic is running. These are not eligible p95 evidence and do not meet the overall interaction target. Keep the old0445 preview; no promotion merely for functional correctness. Report-only cache design audit is ongoing before any larger schema/cache change. Full-scope/current-metadata/cancellation guarantees remain mandatory.

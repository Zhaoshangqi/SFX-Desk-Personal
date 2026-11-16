# Search-quality collector: independent spec and code review

Date: 2026-09-09. Disposition: **changes requested** for the scoped collector evidence and isolation boundaries; not a finding that original data was actually modified.

## Scope and evidence

Independent review task, with spec-compliance inspection followed by correctness/isolation inspection. Reviewed only the new collector, corpus and tests against `E:\zhaoshangqi\AI\soundseeker-model-kit\docs\superpowers\plans\2026-09-09-search-quality-corpus.md:7`; existing helpers/service code were read only to trace behavior. No Git operations, tests, harness, benchmark, model execution, GUI/browser/DAW/clipboard control, installation, package writes, or original app/index/audio access were performed by this reviewer. Only this document was written.

Final review incorporates the parent's **v2** collector. The parent reports **34 pure tests passing**, and the earlier 59-case run finished with exit 0 and stable source/input/model identities, still unjudged. These are parent-reported results, not independent execution or final integrity verification. The v2 model-enabled run had not started at the last update. Findings below reflect v2; the fixed authorizer, mode-family and boolean-version issues are not repeated.

Reviewed SHA-256 identities:

| File | SHA-256 |
|---|---|
| `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\collect_search_quality.py:1` | `6AE47E5A256E948BE5A80838E77A6A063BC2F503CF714F276EAB1BE22A7C02B2` |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\search_quality_corpus.json:1` | `5D14FF6F02F1FA663DD529D2DC31618B07D10898A8FEDA8F535078719DE9060F` |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_search_quality_collection.py:1` | `9AFBCF5A7A65A5202014B48A252DCF6603A7AB74C58038151AD17A853935CE31` |

## Coverage established by inspection

- The checked-in corpus really contains **59** cases: 20 English semantic, 20 Chinese hybrid, 4 Boolean, 3 phrase/prefix/compound, 2 natural-negation, 4 onomatopoeia, 3 indexed-reference and 3 gate cases. The successful loop visits every case, without a Top-K shortcut to snapshot membership.
- `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\collect_search_quality.py:148` checks exact totals, unique positive IDs, finite ranking scores, and the actual first 50 API IDs/component scores. The structured-byte hash at line 165 covers **every ordered row and all four columns**, including off-page keyword/semantic scores. The independent ordered-ID hash is not being substituted for the full-score hash. The existing test at `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_search_quality_collection.py:66` explicitly exercises off-page score and order changes. Hashing full rows is not a claim that every public API page was verified or that full raw rows were exported.
- Translation and retrieval diagnostics are copied into JSON; human worksheet ratings remain blank and `qualityParityProven` remains false. Indexed-reference selection uses three distinct owned catalog IDs; the current service maps those existing vectors read-only, and source-audio fallback entry points are denied. This does not verify audio-reference decoding or perceptual quality.
- The updated guard checks canonical exact cloned database targets, explicit URI use and SQLite sidecars, denies ATTACH/DETACH, rejects linked write targets, and blocks audited subprocess/socket/desktop actions during service execution. No current-service call path examined intentionally opens an original app/index database. The two remaining isolation findings below concern unguarded boundaries, not evidence of an actual original-data mutation.

### Earlier findings resolved in v2

- `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\collect_search_quality.py:182` now binds `desktop_schema.sql`; the pure regression at `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_search_quality_collection.py:182` checks inclusion. The earlier missing-SQL-source finding is closed by inspection.
- `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\collect_search_quality.py:216` now separates each family's first call from subsequent shared-cache samples. The baseline families correctly yield 1 + 19, not 20 warm samples. The trace at line 303 explicitly includes `embed_text` cache hits and is not called an ONNX inference count. The earlier timing-label/population finding is closed; additional samples required by the master remain later work, not a reason to relabel this run.
- V2 fingerprints the selected cloned input tables before and after execution and validates source sidecar paths in `database_state()`. This improves provenance and closes the missing source-sidecar path-validation portion of the earlier review. It does not by itself establish absence of physical SQLite sidecar writes, as finding 2 explains.
- The parent reports observed translations `咔嗒` -> `I don't know.` and a Chinese no-voices qualifier -> `no sound.`. These are reported translation defects to preserve as evidence, not human audio-relevance ratings. They were not independently reproduced here and are not new code findings against this collector.

## Actionable findings

### 1. [P1] Disable bytecode writes before bootstrap imports

**Anchor:** `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\collect_search_quality.py:20` (NumPy import before the helper import at line 22); related late environment assignment at line 246 and audit installation at line 279.

Unless the launcher already supplies `-B` or startup-level `PYTHONDONTWRITEBYTECODE`, ordinary Python imports can create/update caches outside the UUID scratch directory before any guard runs. The imported helper eventually sets `sys.dont_write_bytecode=True` at `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\benchmark_search_scopes.py:23`, but that is after the collector's standard-library and NumPy imports. Assigning the environment variable inside `main()` does not retroactively protect those imports. Depending on the launch environment, writes may land beside installed modules or under the shared `PYTHONPYCACHEPREFIX`, neither of which is the unique scratch root.

**Action:** require and record bytecode suppression at interpreter startup, or establish it before other collector imports. The parent can verify the existing invocation without modifying running source. Test the bootstrap contract with an empty cache in an isolated harness. This is a conditional write path, not a claim that the current launch took it.

### 2. [P1] Source SQLite reads do not establish scratch-only physical writes

**Anchors:** `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\collect_search_quality.py:201`, `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\collect_search_quality.py:248`, and the postflight call at line 329.

The source QA database is opened with `mode=ro` before the audit hook, then reopened after `guard.active=False`. V2 now validates its sidecar paths, but read-only SQL access does not itself forbid SQLite WAL-index/SHM creation or maintenance in the source directory. With a WAL database requiring that maintenance, native SQLite can therefore write outside the UUID scratch root even when all paths are ordinary owned files. Logical source/clone input-table equality cannot detect or disprove such physical sidecar changes. The report's general native-sandbox disclaimer does not establish the stronger scratch-only write requirement in the plan.

**Action:** use a verified stable, WAL-consistent source snapshot/read strategy that cannot write source sidecars, retaining the new sidecar validation. Do not simply add `immutable=1` to an unverified live WAL database and risk omitting committed changes. Add an owned synthetic WAL/sidecar harness case. No source QA sidecars were inspected during this review; the previous or next run must not be certified physically zero-write solely from its table hashes.

### 3. [P2] Verify and retain the actual second-page component scores

**Anchor:** `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\collect_search_quality.py:306` through line 309.

The second-page check compares only IDs, total and session ID. It neither verifies its API component scores against snapshot rows 50–99 nor stores the page records in the report. An API-page regression that returns correct IDs but drops or corrupts `keywordScore`/`semanticScore` passes, while the internal full-ranking hash remains unchanged. The existing off-page hash test proves internal snapshot coverage, not this public-page contract; the plan explicitly calls for actual Top50/page API evidence.

**Action:** validate and persist this already-requested page, including its three scores, exact-total/hasMore metadata and expected row order. Add a fake-service second-page score-mismatch regression. This requires no full pagination sweep and should stay outside query/page timing measurements.

### 4. [P2] Enforce the fixed case set instead of only family presence

**Anchors:** `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\collect_search_quality.py:142` through line 144; `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_search_quality_collection.py:19` through line 26.

Removing `bool-not` or `gate-manual` leaves the English/Chinese counts, family set and reference slots valid, so the loader and current preservation test accept 58 cases. The run can still set `collectionComplete=True` for that reduced corpus at line 317. Likewise, gate-family membership does not require a retrieval policy. The current checked-in file does contain all 59 cases, so this is not a claim that the parent's completed execution omitted one; it is a real hole in the fixed-corpus acceptance contract.

**Action:** pin the versioned required case IDs and their required query/mode/policy/reference semantics, and reconcile completed IDs against that manifest. Add regressions for removal of one adversarial case and removal of a gate policy without removing its family.

### 5. [P2] Supply a matching ungated hybrid control for the hybrid gate

**Anchor:** `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\search_quality_corpus.json:431` through line 439.

`gate-hybrid` requests hybrid auto-gating for the English metal-door query and instructs the reviewer to compare it with an all-candidates anchor. The matching English baseline at line 13 is **semantic**, not hybrid; the Chinese hybrid baseline has a different lexical query. Hybrid RRF scores and keyword-retention membership can differ even without gating, so neither is a valid ungated hybrid control. Independent full hashes cannot establish the missing subset/retained-score comparison.

**Action:** collect a same-query, same-mode, same-filter ungated hybrid control as auxiliary evidence without dropping any of the 59 fixed cases. Compare retained IDs/order and component scores while full rows are available, and bind the control to the gate report. This remains a mechanical retention check, not a human relevance or original-product oracle.

### 6. [P2] Finalize report and worksheet as a fail-closed artifact set

**Anchors:** `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\collect_search_quality.py:329` through line 338, and worksheet writing at line 341.

All accumulated evidence remains only in memory until postflight database/source/model checks finish, and those checks are outside the exception handler. If the source becomes unavailable, an idle-job check fails, or a model read fails at this stage, all 59 collected entries can be lost without a failure report. Conversely, `report.json` may already contain `collectionComplete=True` before `review.csv` is written; a CSV write failure then leaves a success-marked report with a missing/incomplete required worksheet. Helper-only tests do not exercise either lifecycle failure.

**Action:** persist an explicitly incomplete checkpoint before risky postflight work; record postflight failures in the report, and only publish final completeness after both artifacts are successfully written. Keep failures visible rather than recovering a success flag from partial files. Have the parent add fake postflight/CSV failure cases to the pure harness after the live run.

## Acceptance boundary and handoff

The earlier run is complete according to the parent; preserve its identities and unjudged evidence. Resolve or explicitly evidence the two conditional P1 boundaries before certifying v2 as scratch-only. Address the scoped P2 findings before calling the report/worksheet contract complete, and let the parent run pure tests and any explicitly authorized harness. This review does not authorize benchmark reruns or original-data access. If another run starts, do not change its collector/service/corpus identities while collection and final hashing are in flight.

Successful collection means current **Python-service evidence collected**, not search-quality parity, packaged-worker/native IPC parity, original-product timing equality, or completion of R2. Full ordered hashes preserve the chosen evidence design; they are not perceptual relevance scores. Keep **all 57 acceptance rows and R0–R9** intact, with R2 still in progress and all outstanding visual, device, listening, DAW and original-product/manual gates unpassed.

## Remediation handoff received — final re-review pending

The parent accepted the remaining findings and proposed the following changes before another v2 run. This addendum records intent only: the revised implementation and its test receipts have not yet been inspected, so it does not close the six outstanding findings or authorize a run.

- Replace every source-QA SQLite open with Windows read handles using `FILE_SHARE_READ` only, held while copying/hashing the main database and any WAL/journal. Existing incompatible writer/delete handles cause safe refusal; no retries that delete or alter sidecars. SQLite may open only copied databases inside the unique owned scratch root.
- Do not copy source SHM into the working clone; hash it as source evidence and let SQLite reconstruct scratch-local shared state. Re-pin and hash source bytes afterward. The parent will add owned synthetic WAL and held-writer tests.
- Add retained second-page API score records and exact snapshot comparisons; pin all 59 required case identities and semantics; add a matching ungated hybrid auxiliary control with full retained-subset/order/raw-score evidence; and preserve explicit finalization-failure receipts.
- Retain the already inspected SQL-source binding and first-family/followup timing split. Bytecode suppression must still be established before bootstrap imports, whether by an enforced launcher contract or an early entry-point change; the proposed source-copy mechanism does not resolve that separate P1.

The bounded final re-review will inspect only these changed boundaries and the parent's pure-test/harness evidence. In particular, verify that read handles cover the complete source-copy interval, that sidecar presence/identity and main/WAL consistency are accounted for, and that a refused or failed capture cannot produce a success-marked artifact set. Logical clone validation must happen only after the source snapshot is safely captured; source-byte stability must not be confused with mutable scratch SHM or expected history writes.

No additional tests, benchmark, original-data access, source/package changes, or plan re-audit are requested of this reviewer. The parent should provide the final frozen collector/corpus/test identities and relevant test results when ready. All 57 acceptance rows, R0–R9, unjudged relevance, and the Python-service-only timing scope remain unchanged.

## Final bounded re-review — implemented candidate

**Disposition: APPROVED for this scoped collector implementation. No remaining actionable P1/P2 findings were identified.** This disposition supersedes the earlier changes-requested status and pending-remediation addendum for the exact file identities below. It follows inspection of the actual changed source and tests, not acceptance of proposed intent.

All six previously open findings are closed by source inspection:

| Prior finding | Implemented closure and exact anchors |
|---|---|
| 1. Bootstrap bytecode writes | `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\collect_search_quality.py:3` sets `sys.dont_write_bytecode` before other collector imports; the snapshot helper does the same at `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\quality_source_snapshot.py:3`. Runtime/interpreter bytecode flags are recorded at collector line 309. |
| 2. Source SQLite physical writes | `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\quality_source_snapshot.py:55` holds all acquired source handles through capture; `CreateFileW` at line 60 requests `GENERIC_READ`, `FILE_SHARE_READ` only and `OPEN_EXISTING`. Existing incompatible writer/delete handles fail rather than being retried destructively. Existing main/WAL/journal/SHM files are hashed; only main/WAL/journal are copied with exclusive creation at line 75, and source sidecar presence is rechecked at line 89. The source calls at `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\collect_search_quality.py:300` and line 394 use this helper, not SQLite. All collector `database_state()` call sites now target the copied scratch database; recovery/integrity SQL also runs only on that copy. |
| 3. Second-page scores | `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\collect_search_quality.py:160` checks actual page identity, exact total, continuation, order and all three public scores against rows 50–99, and preserves the page records. The main loop saves that evidence at line 372. |
| 4. Required 59-case semantics | `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\collect_search_quality.py:106` requires the reviewed complete corpus SHA-256 before loading it. The unchanged pinned file contains all 59 original case identities and query/mode/policy/reference semantics. Completion additionally reconciles the ordered executed case IDs against that corpus at line 380. |
| 5. Ungated hybrid control | `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\collect_search_quality.py:352` derives a same-query/mode/filter control by removing only the retrieval policy for each of the three gate cases. Full control rows are retained for comparison, control Top50/full hashes are recorded, and `verify_gate_subset()` at line 174 checks the complete threshold-selected membership, order and every component column, including hybrid keyword retention. These auxiliary controls do not replace any of the 59 fixed cases. |
| 6. Finalization completeness | `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\collect_search_quality.py:249` catches individual postflight-check failures and makes completion false while retaining error receipts. `write_artifacts()` at line 260 writes/publishes the worksheet before the final report, records worksheet failure as incomplete, and publishes the report through a temporary file. Thus the two reviewed postflight/CSV failure paths no longer silently lose the collected report or leave a success-marked final report with a failed worksheet. |

The earlier SQL-source and timing corrections remain present: `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\collect_search_quality.py:198` binds both `desktop_schema.sql` and the new snapshot helper; line 234 separates each family's first query from subsequent shared-cache queries. The runtime-text trace at line 365 explicitly includes cache hits rather than claiming inference counts. Auxiliary controls explicitly disclose that they warm caches before gate queries. The full ordered ranking hash still covers off-page component scores; Top50 and second-page evidence remain public API records rather than reconstructed filename judgments.

### Frozen identities inspected

The following identities were read twice during this bounded review and were unchanged:

| File | SHA-256 |
|---|---|
| `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\collect_search_quality.py:1` | `AA33EA5693AA08FFF4E904C6B1CFDA7151ED8599188389FC3006753A82D778CC` |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\quality_source_snapshot.py:1` | `435D9AFFEA29FFBCD2A6D2399143BE03B5076E69294583F0ADA4EC7426F49934` |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\search_quality_corpus.json:1` | `5D14FF6F02F1FA663DD529D2DC31618B07D10898A8FEDA8F535078719DE9060F` |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_search_quality_collection.py:1` | `D10B0E1A27687513BC09DEEC666B00DE328B6A033544F6DBC9F92ADE4A7EF15C` |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_quality_source_snapshot.py:1` | `B32FA0B7D12487B072A8B1B97392304377D9445718FDC4F5A81B6370B91CB741` |

### Verification and acceptance boundary

The reviewer read the parent's test receipt at `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\search-quality-reviewed-green.log:1`, which records **44 passed in 0.57s**. Test source inspection includes the three Windows snapshot cases at `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_quality_source_snapshot.py:17` (committed WAL survives copying without source-byte changes), line 36 (held writer refuses capture), and line 45 (existing destination is not overwritten), plus the new page/corpus/gate/postflight/CSV regressions. These tests were not rerun by this reviewer.

At the final parent update, all **59 fixed queries plus 3 matched auxiliary controls** had executed and postflight hashing was still running. Execution progress is parent-reported; this review does not certify the final live report or its pending integrity results. The parent may finalize this evidence increment only after those actual checks and artifact publication succeed. No source, test, corpus, package, or model files were changed by this reviewer; only this review document was appended. No benchmark/tests were started during the live run.

Approval is limited to the reviewed collector increment. Translation defects remain recorded defects, human relevance remains unjudged, and Python-service timings do not establish packaged/native/original timing equality. **R2 remains in progress; all 57 acceptance rows, R0–R9, and outstanding manual/audio/DAW/device/visual gates remain intact.**

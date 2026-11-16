# Fixed query evidence and remaining fidelity defects

Status: **evidence increment complete; product quality parity not accepted**. Parent plan: `../superpowers/plans/2026-09-09-search-quality-corpus.md`. The previous turn completed browse-read optimization and package promotion; this turn adds reproducible real-scale evidence and identifies the next actual production differences. It does not replace the full R0–R9 /57-row goal with a report-only target. R2 remains in_progress.

## Frozen artifacts and validation

The reviewed current-source collector runs against a new owned copy of157738 available files /157518 active mapped vector files, using0445 candidate models. It executes59 fixed cases plus3 matching ungated controls, not the packaged/native IPC path. Each fixed case captures full ordered four-column snapshot hashes, actual Top50 metadata/component scores, translation/gate diagnostics, requested runtime text and the actual second page with all component scores verified. The59 cases include20 English semantic,20 Chinese hybrid, Boolean/phrase/prefix/compound, natural negation, onomatopoeia,3 existing indexed references and3 gate policies. Required corpus bytes are version-pinned; dropping a case cannot silently retain collection acceptance.

- Consolidated receipt: `reports/search-quality-corpus-2026-09-09.json`.
- Full v2 evidence: `.cache/search-quality-affd7b8dce71409482126618eeef3f64/report.json`, SHA256 `44f13f4849fae191ad963bbcfea58672828f32a673b47a3dd1149b3e2d9be035`.
- Listening worksheet: `.cache/search-quality-affd7b8dce71409482126618eeef3f64/review.csv`,2950 rows, SHA256 `cb7642bbd3d24aa98a282262be9d6d1bea5613942e855316529d41113bd8962e`. All relevance0–3 and notes cells remain blank. CSV strings are formula-escaped; no automatic filename-derived quality score is assigned.
- Fixed corpus: `scripts/search_quality_corpus.json`, SHA256 `5d14ff6f02f1fa663dd529d2dc31618b07d10898a8feda8f535078719de9060f`.
- Final collector: `scripts/collect_search_quality.py`, SHA256 `aa33ea5693aa08fff4e904c6b1cfda7151ed8599188389fc3006753a82d778cc`.
- Source snapshot helper: `scripts/quality_source_snapshot.py`, SHA256 `435d9affea29ffbcd2a6d2399143be03b5076e69294583f0ada4ec7426f49934`.

Final pure/native-fixture contract suite:44 passed in0.57s, `.cache/search-quality-reviewed-green.log`. Red runs were retained for missing collector, URI/ATTACH/mode/version, full-page/corpus coverage, snapshot helper and finalization contracts. Final real collection: normal exit0, all59 cases collected without warning,3 full gate/control comparisons exact,64 history drains clean with committed receipts, and no postflight errors. Source physical bytes, logical clone inputs, service/collector source hashes (including executed SQL), and model hashes are unchanged. `collectionComplete=true` means evidence collected, while `humanRelevance=not_scored` and `qualityParityProven=false` remain explicit.

The first pre-review v1 run is retained at `.cache/search-quality-0a73462a0e264d80a7e1047906448567/report.json`. Its59 cases produced useful evidence, but it lacked source-sidecar physical-write proof, complete page-score evidence and matched hybrid gate controls. Do not relabel that run as having v2 guarantees or overwrite it with new receipts.

## Isolation and independent review

The final collector never opens the source QA database with SQLite. Windows `GENERIC_READ` / `FILE_SHARE_READ` handles pin the main DB and all present WAL/journal/SHM files, rejecting incompatible writers/deleters while copying and hashing. Only DB/WAL/journal bytes enter the new scratch directory; SHM is rebuilt there. No immutable-WAL shortcut or source-sidecar deletion is used. An owned synthetic abruptly exited WAL writer proves committed data survives the copy and source bytes do not change; a held writer is refused, and existing output is never overwritten. The original installation/index/audio are not written or executed.

Bytecode suppression is established before bootstrap imports and the actual command used `-B`. During service execution Python audit/database guards deny processes, sockets, source-audio fallback, unexpected SQLite opens, ATTACH/DETACH and writes outside scratch. This is not an OS sandbox against arbitrary native-library code. The source-copy write exclusion is provided by the actual Windows file handles, not inferred from SQL `mode=ro`. Postflight and CSV failures force an incomplete receipt instead of leaving a success-marked JSON beside a missing worksheet.

Independent review: `2026-09-09-search-quality-collector-review.md`. Initial changes-requested findings are retained, followed by an actual-source final approval with **no remaining scopedP1/P2**. The reviewer read44-test evidence but did not run tests or models. Parent completed the final postflight and artifact checks afterward. There were no builds/tests concurrent with the real corpus measurements.

## Measured cost, not original-app parity

| Family | First family call | Following19 median / p95 | All20 median / p95 |
|---|---:|---:|---:|
| English semantic |3489.897ms|909.578 /1120.276ms|909.736 /1239.561ms|
| Chinese hybrid |3247.963ms|1201.457 /1568.049ms|1209.061 /2785.776ms|

The families share one runtime/caches and run interleaved; first calls follow file copying/hash reads and are not OS-disk cold. Following19 are not20 independent cache-cold samples. The higher all20 Chinese p95 is retained, not discarded. Timers cover service queries, not native-window responsiveness, listening or original SoundSeeker. Proof, history drains and3 matched gate controls occur outside query timers and warm caches. Requested text traces include runtime cache hits and are not an ONNX execution count.

Auto semantic and hybrid retained4353 candidates; manual0.2 retained13830 from157518. Same-query/mode/filter ungated controls establish exact full membership, parent order and raw/rank-score retention for the current documented threshold policy. Fewer returned candidates do not prove better relevance; the original native threshold formula remains unverified.

## Concrete next production changes

The independent resource audit `2026-09-09-search-query-fidelity-audit.md` verifies26/26 extracted resource hashes, not a fresh original process trace. It identifies these current-source differences:

1. **QF-01 + QF-03 first:** implement original-evidenced keyword-refinement grammar and preserve the ordered parent result subset/component-score provenance. Original client refinement supports case-insensitive OR/comma alternatives, minus exclusions, phrases, explicit prefixes, extension-atom omission and camel-case token matching over explicit metadata fields. Current within-parent keyword search uses root FTS and recalculates BM25/RRF. Keep root FTS/saved-root behavior distinct; filter the complete parent, not the visible page. Test raw metadata projection, path-only discrimination, off-page matches, cancellation, identity and persistence before wiring the UI.
2. **QF-02:** preserve trusted semantic ancestor context separately from the visible leaf query. The original bridge composes ancestor and child query text; current service embeds the child alone. Retain full parent membership and fail-closed semantics, define keyword/audio ancestor treatment, and version persistence/cache identity without silently truncating a child qualifier at the77-token limit. Original native preprocessing is still unknown.
3. **QF-04:** separate include/exclude keyword constraints from descriptive CLAP text; persist/filter them without widening a parent scope. Forwarded original request/UI capability is proven, but native matching/filter-order details are not.
4. **Observed translation defect:** both actual runs translate `咔嗒` to `I don't know.`. Final `runtimeTextRequests` proves that incorrect string reaches `ClapRuntime.embed_text`, not just the display label. `只有雨声，没有雷声和人声` becomes `There's only rain, there's no thunder, there's no sound.`; “人声” has lost its voice meaning. Treat these as real query-understanding defects requiring an explicit sound-domain correction strategy and regression coverage, not a human rating or proof of original-model behavior. Do not quietly hardcode one benchmark phrase and claim general Chinese parity.

## Package and full-goal boundary

No production app code or package is promoted in this evidence turn. Current preview remains `portable-candidates/browse-read-20260909-0445/SFX Desk Personal/`; all254 previously captured source/build/test entries and297 package entries were rehashed and still match, and default `data/` remains absent. New collector/test files are additional evidence tooling, not silently included in that older manifest. No GUI, browser, clipboard, OLE, original app or DAW was controlled. R2, R3–R9 and all57 original row IDs retain their scope; real REAPER receive/reopen, waveform gestures, device/listening, visual and original-app quality/performance gates remain open. Next implementation prioritizes the proven refinement defects rather than another generic benchmark or RRF rewrite.

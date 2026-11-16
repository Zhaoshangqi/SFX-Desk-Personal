# Fixed search quality corpus and fidelity checks

Parent: `2026-09-08-full-fidelity.md`, R2A/R2C. Previous turn is progress: browse optimization, actual package comparisons and final254/297 identity checks are complete. R0–R9 and all57 rows remain the goal; manual original-app/DAW/listening gates are not bypassed.

## Design

Implement the already-required fixed bilingual, Boolean/phrase, negation, onomatopoeia and indexed-audio-reference query set. Capture current-source Top50 metadata and component scores, translation, gate diagnostics, full ordered snapshot hashes, exact totals, startup/query/page timing and explicit unscored relevance fields. Twenty distinct English semantic and Chinese hybrid queries retain the existing baseline topics; additional adversarial queries expose semantic-input and lexical behavior. A second candidate cannot be declared better by counts or self-scored filenames. Human ratings and original-product comparison remain missing until actually obtained.

Use a new UUID directory under project `.cache` and never decode original source audio. After independent review, the source capture uses Windows read-only handles with deny-write/delete sharing, holds all present DB/WAL/journal/SHM files, and copies DB/WAL/journal bytes only into scratch. SQLite never opens the source QA files; copied SHM is rebuilt only in scratch. Existing writer handles cause refusal; no deletion or immutable-WAL shortcut. Use existing indexed reference vectors. Keep candidate0445 read-only and unchanged. Source/vector/model identities and before/after physical-source/logical-clone evidence bind the output. Inside service execution deny subprocess/network, writes outside the exact scratch root and SQLite opens outside exact cloned databases; platform import probing uses the existing bounded local-version context. CLI only, no UI/DAW/clipboard, no installation or C: output.

Selected architecture: current Python service with full in-memory snapshot hashes and actual Top50/page API records, not thousands of timed proof-page RPCs that obscure query/model cost. Keep packaged evidence separately scoped to the previously verified0445 binary. Rejected: filename-based automatic quality scores, executing original JS, original index writes, silently accepting model fallback, or narrowing candidates for speed.

## Steps

| Step | Status | Evidence |
|---|---|---|
| Recheck behavior and corpus gaps | completed | Current runner covers20 topics but lacks fixed Boolean/negation/onomatopoeia/reference Top50 review corpus; independent original contract audit continues as sidecar |
| Test corpus and isolation contracts | completed | Missing collector red, initial28green; added URI/ATTACH/family/version contract red4. Fixed59-case corpus covers all required families |
| Implement collection and review | completed | Independent review findings addressed: native read-only WAL capture,44 contract/guard tests, fixed59 manifest, SQL binding, full second page, matched gate controls, failure receipts and cache timing labels; bounded re-review pending |
| Run fixed real-scale corpus | completed | Reviewed v2 exits0:59 fixed cases,3 matching gate controls,2950 unjudged rows,64 clean history drains; pinned source/clone/model/source hashes unchanged. Independent review approves with no remaining scopedP1/P2 |
| Record next fidelity changes | completed | Master marks only fixed corpus construction done; README/receipt/checklist retain0445 and all57/R2/R3-R9 gates. Next production priority is QF-01/QF-03 followed by semantic context/constraints and observed sound-word translation defects; no full-quality or completion claim |

## Files

- `scripts/search_quality_corpus.json`: versioned fixed cases and human scoring guidance.
- `scripts/collect_search_quality.py`: validation, isolation, snapshot evidence and local report/worksheet collection.
- `scripts/quality_source_snapshot.py`: Windows read-only source-file pins and WAL-consistent scratch byte copy; never invokes SQLite on source.
- `tests/test_search_quality_collection.py`: pure contract/guard tests without original data or GUI.
- `tests/test_quality_source_snapshot.py`: owned synthetic committed WAL, writer refusal and no-overwrite regression.
- `docs/verification/2026-09-09-search-query-fidelity-audit.md`: independent original contract findings.
- `docs/verification/2026-09-09-search-quality-corpus.md`: final report identities, timings, findings and unpassed gates.

If inspection exposes a production difference, record it and prioritize its implementation; this evidence task does not redefine completion as merely producing reports. Native/source packages remain untouched unless a separately tested production fix is actually ready.

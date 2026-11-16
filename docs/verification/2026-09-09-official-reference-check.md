# Official reference check and canonical vocabulary-ID delivery

## Disposition

The approved isolated reference check is complete. A proven Chinese source-token ID defect is fixed and shipped in `portable-candidates/reference-vocab-20260909-1530/SFX Desk Personal`. `Start-SFX-Desk.cmd` now selects this candidate. This is not acceptance of SoundSeeker ranking parity: `蛛丝发射`, the supplied FPS description, and the independent English/native ranking discrepancy remain unresolved.

The previous1418 package remains byte-identical. Original installation/index paths and the actual personal data profile were not modified or used for worker QA. No original app execution/control, original-audio listening, desktop GUI, native drag/drop, DAW, or visual playback performance test occurred in this increment.

## Approved isolated dependencies

- Environment: `.toolchains/reference-translation-20260909`, created with E Python3.11.9 and read-only reuse of existing E Torch2.6.0+cu124 through system site packages.
- Installed into that environment only: transformers4.44.2, sentencepiece0.2.0, sacremoses0.1.1, huggingface-hub0.36.2, safetensors0.8.0, tokenizers0.19.1.
- Existing product `.venv` and global E Python packages were not replaced. Reference dependencies are not added to the portable runtime.
- Dependency download/cache/temp/build output stayed on E. Six pinned public config/tokenizer assets totaling3,230,840 bytes were downloaded; no model weights or private queries/index data were transferred.
- Assets: `.cache/official-translation-reference-20260909`, with a download receipt. Environment/version/hash receipt: `.cache/reference-environment-verification.json`; install receipts: `.cache/reference-install-dry-run.json`, `.cache/reference-installed.json`.

Upstream assets are pinned to [Helsinki-NLP/opus-mt-zh-en revision cf109095479db38d6df799875e34039d4938aaa6](https://huggingface.co/Helsinki-NLP/opus-mt-zh-en/tree/cf109095479db38d6df799875e34039d4938aaa6). Vocabulary attribution and upstream license links are recorded in `LICENSE_NOTES.md`; this is not a general distribution authorization for other assets.

## Independent reference result

`scripts/verify_official_translation_reference.py` runs Hugging Face Marian against the same existing copied safetensors weights, offline, CPU, one thread. The script verifies expected tied aliases rather than ignoring arbitrary missing weights.

- Maximum encoder difference:1.7881393432617188e-6; maximum decoder logit difference:1.9073486328125e-5 across the five controls.
- Under the same beam4 and masking settings, the official implementation also yields `The spiders fire.` for `蛛丝发射` and the same poor FPS translation. Beam6 does not repair those meanings.
- `铠甲` is a genuine tokenizer discrepancy: converted IDs `[7,0,8983,0]` versus official IDs `[7,63655,8983,0]`. Legacy output is `A.`; canonical output is `Armor.`.
- The wider raw-tokenizer audit finds12 differing Chinese input-ID cases among62 controls. Mapping encoded pieces through the canonical shared vocabulary matches the official source IDs for all62 controls. Separately,66 CLAP RoBERTa input/mask comparisons match the official tokenizer.
- Product-path validation passes62 controls covering actual Chinese encoder input and intentional English passthrough. These are token-contract checks, not62 generation or relevance acceptance cases.

Evidence:

- `.cache/official-translation-parity-6de30ff2d61b4369ae68a54286da44e8/report.json`, `.cache/official-translation-parity-final.log`.
- `.cache/reference-tokenizer-audit.json`, `.cache/production-token-contract.json`.
- Reusable scripts: `scripts/fetch_translation_reference_assets.py`, `scripts/verify_official_translation_reference.py`, `scripts/verify_translation_token_contract.py`.

Numerical/token parity under inspected settings does not prove which query-processing path the native application actually selects, or reproduce native preference/fusion/filter logic.

## Root cause and shipped fix

The converted Unigram source tokenizer can return literal pieces whose shared-vocabulary entries are absent from its converted table. It also declares unknown ID0, the same ID as EOS. Sending those IDs directly to Marian can lose ordinary SFX meaning, not just rare decorative characters.

`src/sfx_model_kit/translation.py` now optionally loads the manifest-declared `source-vocab.json`, verifies SHA256 and the full unique in-range integer mapping, checks special-token identities and shared known-piece IDs, then maps every encoded piece through this canonical vocabulary. Truly absent pieces use the real unknown ID1, never EOS0. This does not claim to recover the meanings of genuinely unknown text. Legacy model folders without the declared asset retain the explicit unknown-input guard.

The canonical file is the exact upstream `vocab.json` bytes renamed to `source-vocab.json`:1,617,902 bytes, SHA256 `c0f79ee4c413ccb24cd808a0c727eec85b2130f23c82802cc1caeb07b5f0d458`. The four pre-existing translation encoder/decoder/tokenizer assets remain unchanged; only the manifest and new vocabulary asset change. `scripts/export_translation.py` preserves/includes and validates the vocabulary contract for future exports. No ONNX re-export was run in this increment.

No query-specific substitutions, screenshot score/count fitting, fusion-weight changes, automatic-filter default changes, model replacement, or index rebuilding were introduced. A diagnostic frontend test received a TypeScript undefined-access correction; this is not a production layout change.

## Same-index before/after retrieval

`scripts/verify_canonical_query_retrieval.py` uses the same owned141638-primary-vector view, the same text/audio embedding space and raw CLAP ranking. It reconstructs the pre-guard legacy input path for comparison, without modifying source indexes or metadata. Nine cases completed.

| Query | Legacy → canonical translation | Observed first-result change |
|---|---|---|
|`狗在远处吠叫`|`It's a long way from here.` → `Dogs barking far away.`|Train recording → animal-shelter dogs barking|
|`镭射枪`|`Shoot.` → `Laser gun.`|Synthetic ricochet → laser-gun BioBlaster full-auto|
|`铠甲`|`A.` → `Armor.`|Clarinet → metal rod; correct translation is not proof of satisfactory armor ranking|
|`蛛丝发射`|Unchanged: `The spiders fire.`|Unchanged robot-voice leader; original laser leaders not reproduced|
|Supplied FPS description|Unchanged poor translation|Unchanged clothing leader; native armor leaders not reproduced|

Other fire, bell, mechanical-click and metal controls are preserved in the report. Not every case improves, and no listening-based relevance acceptance is claimed. Evidence: `.cache/canonical-query-retrieval-e4578d78378e49cd80bc49568eb9550d/report.json`, `.cache/canonical-query-retrieval-final.log`. The earlier non-final replay stopped on an overly strict true-unknown guard; the final implementation uses official unknown ID1 and was rerun successfully.

## Verification and delivery

- Red/green: four canonical recovery failures before implementation, plus a separate true-unknown regression failure before correcting fallback. Logs: `.cache/reference-canonical-red.log`, `.cache/reference-unk-red.log`.
- Final focused Python run:181 passed in27.14s across translation, translation search guard, desktop service, search cancellation and retrieval policy tests. Log: `.cache/reference-verified-python.log`.
- Focused frontend diagnostic suite:5 passed. Log: `.cache/reference-final-frontend.log`. This is not the full frontend suite.
- Bounded independent read-only review: no confirmed P1/P2 findings in the translation contract/tests/exporter. Review is supplementary, not a substitute for the executed tests.
- Fresh worker packaging, frontend typecheck/Vite and Rust release build pass. First build exposed the diagnostic test's TypeScript issue; the final retry reused the just-built worker after fixing that test. Final log: `.cache/reference-vocab-build-final.log`.
- Frozen-worker acceptance exits0, exercises actual `铠甲` and dog translations, synthetic indexing/search/preview/export/clipping/UCS, and model-free durable search-tree restart. Synthetic source unchanged. Report: `reports/packaged-worker-2026-09-09-153334.json`; log: `.cache/reference-vocab-packaged.log`. The intentionally broken synthetic WAV is expected to fail indexing, not an unexplained acceptance failure.
- Existing owned QA library reuse:157738 metadata records,157518 vectors,220 metadata-only records,639 translated facet rows. `reused=true`, `sourceUnchanged=true`, same generation `24d06d6b-0500-4408-ab2c-586b887fa696`, clean worker exit. Packaged sidecar binds the existing real personal data root, but QA overrides it with an isolated snapshot; `actualPersonalProfileUsedByWorker=false`, `desktopUiLaunched=false`. Report: `.cache/import-usability-e7555dd7647943abb0b70a8920148b34/packaged-reference-vocab-20260909-1530.json`. Timings from concurrent acceptance runs are not performance benchmarks.

| Artifact | SHA256 |
|---|---|
|1530 app|`03049bd6db726b6490cd581aa6a5957f4b0e0769d2a4ce8adb7d52524a9c1161`|
|1530 worker|`98de608e1d31ccfc42b76a773e573e831b46395d38a8ef46f90ce20bda8a41c0`|
|Preserved1418 app|`c1b7c9baedb3f6495161c50188fa989c1faaa625eeea994ae0dd7b9647951412`|
|Preserved1418 worker|`5fb3c9580017fe53c2c561a20c4ffc169a138196cf46fba46b4d87599df066e1`|

## User retest and open work

Close the old personal-app window and run the root `Start-SFX-Desk.cmd`. It points to1530 and uses `personal-data/default`; no new scan is required for this query-side fix. Enter the query and press Search again: restoring an old frozen search-history node intentionally restores its old result order and is not a fresh-model test.

The reported spider/FPS discrepancy and native English query/ranking path remain open. Do not claim SoundSeeker-equivalent resources, scores, result counts, or visual playback smoothness from this delivery. The next parity investigation must establish native runtime query processing/ranking evidence instead of guessing from component-file identity or hardcoding sample phrases.

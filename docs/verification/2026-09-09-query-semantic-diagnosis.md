# Spider-web query discrepancy — diagnosis, not ranking acceptance

Historical pre-reference checkpoint. The later approved reference check ships a canonical vocabulary-ID fix in1530 and updates the launcher; see `2026-09-09-official-reference-check.md`. The spider/FPS ranking gap described here remains unresolved. Statements about an unchanged launcher and source-only guard below describe this earlier checkpoint, not the current delivery.

## Current disposition

The reported relevance discrepancy remains unresolved. Do not label this increment an accuracy fix, original-ranking reproduction, or a delivered new package. The1418 launcher, application and worker remain unchanged. A separately proven unknown-character guard is source-only pending the next verified delivery. No original process execution/control, original database writes, audio access, reindexing, new dependency installation, or live personal-profile QA occurred.

## Exact reproduction

The literal is `蛛丝发射`, not `蜘蛛丝发射`. The personal translator emits `The spiders fire.`. The owned CLAP model and imported141638 primary vectors reproduce the screenshot's first three robot-voice files exactly, with raw cosine scores .523541/.513554/.509634. This is actual model ranking, not a result-table identity/display error.

Evidence: `.cache/spider-embeddings-ecb2966e1af94c5c982dc2a4f09b466f/report.json`, `query-embeddings.npz`, invocation `.cache/spider-embeddings.log`, exit0. `scripts/diagnose_spider_embeddings.py` tests ten exact inputs, including English material/action controls and a clearly labeled raw-Chinese bypass; it does not silently rewrite production queries.

ORT_ENABLE_ALL versus ORT_DISABLE_ALL preserves every tested top3. Embedding cosine between variants ranges .9999866–.9999911. No optimizer switch is justified. More faithful English controls yield different plausible families but do not reproduce the original laser leaders; no sample-specific dictionary/prompt was adopted.

## Original saved reference, obtained without running the original

`scripts/capture_spider_query_reference.py` uses the existing deny-write/delete capture helper, then queries only the new E-drive snapshot and an existing immutable E-drive catalog snapshot. Current capture: `.cache/spider-query-reference-9916d0564a03474d995438c95309df0c/report.json`. Both saved lists contain50 ordered IDs resolved against the pinned catalog.

| Stored query | History ID / stored time | Saved count | First three files |
|---|---|---|---|
|`蛛丝发射`|94 /2026-09-09 06:29:08|248|SCIWeap_SHOT Medium Laser Proton Popper Auto; SCIWeap_SHOT Medium Gun Sharp Shooter Auto; HF-DS Volley Large Group Close|
|`The spiders fire.`|93 /2026-09-09 06:29:00|1155|FIRESizz_Fuse Burn Very Short Mic01; CECK FIRE Gas Lighter; NP03 0530 Country fire burn|

Both `translated_query` values are NULL. The English record is useful additional evidence, not a newly executed controlled native search: history does not persist all filter/mode/preference switches. The previously supplied `armor` comparison independently remains an English discrepancy. Do not infer the native Chinese translation from differing lists, equate the rounded screenshot match score with raw cosine, or claim that discovered equal component files prove the original's runtime-selected path.

Bounded query/model-only reads from the original AppData log show MarianMT beam4 startup and157518 loaded vectors, but not these queries' actual preprocessing/embedding/final score inputs. No authentication/license settings were read or modified.

## Result count and lexical hypotheses

The personal screenshot correctly states all/unfiltered. New fresh views deliberately use the prior calibration default `all`; submitted all omits a retrieval policy, and explicit auto/manual selections survive global top-search submission. The explanatory text is **自研** clap-tail-v1, not 自动. This is not an accidental automatic-filter application.

For the actual mistranslated query, the current automatic policy would retain669, threshold .3614183718, with the same robot leaders. Truncation cannot fix that order. Do not force248 or2000, or silently change existing all/snapshot semantics.

One bounded metadata-recall experiment tests content-term OR matching, equal RRF, and a keyword gate against the exact owned/original-index populations, without reconnecting the rejected eleven-field projection to production. For `The spiders fire.`,3554 content-term matches exist. A gate removes many voices but puts the original first file fourth; overlap with the original saved50 improves2→16/50 while exact leading-position agreement remains0. Equal RRF yields only1/50 and still misses the leaders. `armor` remains discordant (original first second under the gate, only7/50 overlap). These results do not establish native behavior or a safe general relevance improvement.

Evidence: `scripts/diagnose_natural_query_recall.py`, `.cache/natural-query-recall-ceb114d99a644a829074fd16512f89d0/report.json`, `.cache/natural-query-recall.log`, exit0. No new lexical gate, stopword policy, fusion weights, score fitting, default threshold, or model substitution was shipped.

## Translation audit and narrow source fix

The existing original and copied source tokenizer declare unknown ID0, which is also EOS. `铠甲` has an unknown `铠` piece; the old translator supplied its EOS embedding and returned `A.` as successful English. `LocalTranslator` now rejects tokenizer-declared unknown input before inference instead of silently accepting that lost character. The error is displayed through the existing service warning path; no unknown token is remapped or guessed.

This does **not** solve the reported spider/FPS cases: both have fully known source pieces and produce the same bad English after the guard. Independent known-piece Viterbi agrees with the supplied tokenizer but is not a raw SentencePiece reference. Alternate mask timing/beam stopping does not repair the two cases; longer decoding introduces repetition. No beam/model/export change was justified.

Detailed evidence: `.cache/translation-contract-8d60d9e4e82d/FINDINGS.md`, `decoding-audit-corrected.json`, `post-fix-controls.json`, `handoff-manifest.json`. Use the corrected audit: the initial diagnostic's pre-EOS reporting list shared the subsequently mutated input list; the correction changes metadata only, not actual inference inputs/results.

The exporter currently checks ONNX against its own handcrafted PyTorch implementation, not an independent HF runtime. Installed transformers/SentencePiece and raw original reference configuration are unavailable. The public [model configuration](https://huggingface.co/Helsinki-NLP/opus-mt-zh-en/blob/main/config.json) and [versioned Marian implementation](https://raw.githubusercontent.com/huggingface/transformers/v4.44.2/src/transformers/models/marian/modeling_marian.py) were inspected read-only: the visible layer widths/counts, scaling and post-normalization structure do not expose an obvious export mismatch, but this is not numerical reference parity or proof of the original's actual configuration. Native startup reports beam4 whereas public configuration lists6; do not replace the observed native setting based solely on the public default.

## Fresh verification and delivery boundary

- Worker TDD evidence:4 expected unknown-input failures before the guard;13 translation-specific tests pass after it.
- Parent: `python -B -m pytest -q tests/test_translation.py tests/test_translation_search_guard.py tests/test_desktop_service.py tests/test_search_cancellation.py tests/test_retrieval_policy.py --basetemp=.cache/spider-final-pytest` —167 passed,26.70s, exit0. Log `.cache/spider-final-python.log`. New service tests prove semantic/hybrid rejection does not call either model or return the full catalog, for all/auto; ordinary keyword search remains usable.
- Parent: `npm.cmd --prefix desktop run test:run -- src/App.retrieval-default-diagnostic.test.tsx --maxWorkers=1` —5 passed, exit0. Log `.cache/spider-final-frontend.log`. These diagnose existing policy behavior, not a frontend production change or full-suite rerun.
- Root `Start-SFX-Desk.cmd:3` still selects1418. Fresh SHA256: app `c1b7c9baedb3f6495161c50188fa989c1faaa625eeea994ae0dd7b9647951412`, worker `5fb3c9580017fe53c2c561a20c4ffc169a138196cf46fba46b4d87599df066e1`.
- No new build or packaged-worker acceptance was run; the source guard is not in1418. No native GUI, playback, DAW-drop or human-relevance acceptance is claimed.
- Independent read-only review of translation.py and its two test files found no confirmed P1/P2; the reviewer did not rerun tests/inference and explicitly confirmed this is not a spider-query relevance fix.

Next evidence needed is a genuinely independent same-weight translation reference and the original native query/score contract. Do not ask for a library rebuild, call model weaknesses proven, or present this diagnostic progress as fixing the user's search.

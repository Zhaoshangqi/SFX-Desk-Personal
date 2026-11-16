# Playback, layout and search comparison — 2026-09-09

## Scope and safety

This increment implements the user's existing independent desktop workflow: ordinary-click audition, Space transport, separate source-channel waveforms, ordinary selected-region transfer, global top search, and a compact SoundSeeker-like workbench hierarchy. The supplied screenshots are references, not evidence that the new native UI was visually accepted.

Original SoundSeeker installation, indexes and source audio remain read-only. No login/trial changes, original application execution/control, browser automation, clipboard/OLE/DAW actions or actual listening are performed. Original SQLite files are analyzed only through E-drive snapshots captured with deny-write/delete read handles. QA/build output stays on E:. Existing personal data and the 1045 package must be preserved.

## Search comparison: confirmed differences, not claimed parity

Literal Chinese control: `FPS游戏中主角修甲时铁板与衣服接触摩擦声`. Original history ID85 records 1684 results and 50 ordered IDs; its first 13 match the supplied screenshot, beginning with `WEAPArmr_Armor Plate Iron Bodyfall 03_B00M_ONE`. English control `armor` is original history ID86, 2000 results; all 50 saved IDs resolve and its first 11 match the second screenshot, beginning with `WEAPArmr_Full Plate Step Walk_B00M_ONE`.

**User clarification after these measurements:** original SoundSeeker had preference-based ranking enabled. The personal diagnostic runs used `neutral`. Therefore these screenshots are not yet like-for-like ranking controls; their differences cannot all be attributed to the encoder or base fusion. A new original `armor` screenshot with preference ranking disabled has been requested. Personal preference ranking is its own documented `usage-prior-v1`, not a claimed reproduction of original weights or imported original usage history.

**Follow-up screenshot supplied in response to that request:** `C:/Windows/TEMP/codex-clipboard-00d75f78-581e-443f-b301-3da64aca240e.png` still shows2000 results and the same first11 files and rounded scores. Treated as the requested preference-disabled control; the preference toggle itself is outside the crop and was not inspected through native automation. This observation does not support preference ranking as the explanation for this English Top11 discrepancy. It does not by itself recover the original base-scoring formula.

1. Installed seed CLAP text/audio and all five RoBERTa assets match the personal model bytes. The application-specific AppData component copy also matches. Marian source weights and source/target tokenizers match; this does not prove native decoder implementation or actual query preprocessing is identical.
2. Original index: 157738 metadata records; 157518 vectors = 141638 primary searchable + 15880 secondary searchable records. Another 220 primary metadata records have no searchable vector. The original UI's 141638 is consistent with primary searchable records. Personal import intentionally retains all metadata and vectors; eligibility must not be confused with deleting imported records or marking physical availability false.
3. Personal Marian translation of the literal Chinese query is `The sound of cross-flash with clothes when the main player in the FPS game is working on the iron plate.` It loses the armor concept and mistranslates friction. The original history has NULL translation, so its actual English input has not been recovered.
4. For that Chinese case, personal hybrid and pure semantic rankings are identical: full-sentence AND-prefix keyword retrieval supplies no matches. The leading personal result is `CL HEAVY SHIRT_STAIR FAST.M.wav` (.676190 raw cosine), while Bodyfall03 is rank42609 (.261921). Thus changing RRF alone cannot fix this particular reproduction.
5. Pure semantic `armor` starts with `Sabre Medium Sheath.wav` (.664298), then Full Plate Step Walk (.663151); current hybrid starts with Steel Handling03. Filtering secondary rows alone does not fix those orders. Sabre, SHIRT and the high-ranked leaves/car-body recording are all primary searchable records.
6. Controlled alternatives—corrected English descriptions, raw Chinese passthrough, common text prefixes, case/punctuation, leading/trailing space, special-token omission and padding/mask variations—do not reproduce both original controls. These are diagnostics only, not shipped query rewrites.
7. Native strings indicate precise BM25, score-aware fusion, CLAP gates and candidate-pool escalation, but do not disclose their complete formula, active values or original query's branch. The original UI prints the returned score rounded to two decimals; that score is not established as raw cosine. No score fitting, filename promotion or query-specific hardcoding is acceptable.
8. Parent follow-up closes the audit's locked-QA mapping gap: one read-only transaction on the owned QA database verifies every one of 157518 SQL `(file_id,row_index,source_id)` mappings against ordered `ids.txt` and `local_ids.json`. Full matrix/IDs SHA256 values match the original pinned receipts. Evidence: `qa-mapping-verified.json`. This excludes vector-row misalignment for the reproduced cases without opening the original database through SQLite.
9. The pinned original FTS schema indexes11 metadata fields, without path; the personal `detail_fts` indexes5 fields including path, with some merged/fallback metadata. Original EXE literal table/population SQL confirms that projection, but numeric BM25 weights and actual MATCH arguments remain unknown. Default unweighted original-snapshot BM25 for literal `armor` has zero overlap between its Top50 and the screenshot's Top11, although all11 match that original FTS term. Field projection is a concrete future alignment target, not proof of the complete original ranking formula. No speculative fusion/projection change was shipped in this frozen candidate.

**Exact original AI ordering remains unresolved and is not a completion claim for this increment.** The supplied preference-disabled English control still differs from personal results; the original Chinese control has not been repeated with preference disabled. Preserving untranslated input and displaying the actual local translation makes the personal pipeline visible; tests/build success cannot establish retrieval parity.

## Evidence

- `.cache/original-query-contract-20260909-readonly/FINDINGS.md` and `query-evidence.json`: Chinese saved IDs, index groups, source/model receipts.
- `.cache/original-armor-query-20260909-eabdc43c5225/armor-query-evidence.json`: English saved IDs and primary flags of the three disputed personal results.
- `.cache/text-vector-contract-20260909-5c784d7743/`: tokenizer/model/component and vector mapping audit.
- `.cache/query-match-b803546f92464480ac3e0da4562922bd/`: owned QA catalog, `report.json`, `variants.json`, `raw-text.json`, `armor-primary.json`, `text-templates.json`, `text-inputs.json`, `text-special-tokens.json`.
- `.cache/armor-fts-native-evidence-20260909-2c7645a2a5.json`: original snapshot schema/raw BM25 Top50, screenshot IDs' term membership, bounded native literal SQL contexts and personal projection comparison.
- `.cache/temp/workbench-handoff.md`: workbench implementation and red/green evidence. Its first full frontend run has one media integration failure; it is not final acceptance.

## Delivery and final verification

Implemented primary eligibility reads explicit `is_primary=false/0` without modifying imported metadata, physical availability, vectors or canonical schema7. Legacy/native records without that flag remain eligible, including metadata-only files. Fresh searches and refinements filter before ranking/paging; old frozen snapshots keep their membership. Category counts use the same policy, while health/import coverage continues to report stored data. Revision-aware bounded caching avoids repeatedly decoding large metadata; absent/untrusted revision tracking uses a read-only uncached fallback.

Owned full-catalog observations: 141858 browse records, 141638 semantic candidates, 220 metadata-only, 15880 secondary excluded; all 639 category labels remain, their counts sum to141638. Eligibility-only cold/warm samples were2306.60/263.57ms, with zero heavy metadata reads warm and35055442 retained bytes. Warm facets sample673.56ms. These are individual stage observations, not complete-search or native GUI p95 benchmarks. Logs: `.cache/primary-eligibility-owned-visible-ids.log`, `.cache/primary-eligibility-owned-facets.log`.

Independent reviews found and the media worker repaired: focused result-row Space activating/restarting the row, a permanently mounted hidden reference dialog incorrectly blocking Space, stale playing state after region-to-main seek, and reuse of a corrupt preview proxy. The producer now reconstructs invalid caches privately, validates the decoded proxy and source identity, and atomically publishes only after cancellation commit. Source-channel data comes from the first source audio stream, separately from the stereo48kHz audition proxy.

Worker evidence: 334 frontend media/integration tests,312 Python media tests, full frontend typecheck; primary initial78 tests and broader112 tests, independent cache/service review80 tests. These overlap and must not be added into a unique test count. Media handoff: `.cache/media-slice-20260909/HANDOFF.md`.

Final parent verification completed with exit0 for each command:

- Full frontend: `npm.cmd --prefix desktop run test:run -- --maxWorkers=2`, 924 passed in46 files,120.20s. Log `.cache/playback-layout-frontend-final.log`. JSDOM media mocks are not real listening.
- Combined focused backend: `python -B -m pytest tests/test_primary_eligibility_cache.py tests/test_primary_eligibility_service.py tests/test_preview_identity.py tests/test_preview_cancellation.py tests/test_audio_clips.py tests/test_desktop_service.py tests/test_import_usability.py tests/test_retrieval_integration.py tests/test_browse_catalog_read.py tests/test_search_sessions.py -q`,277 passed,500.37s. Log `.cache/playback-layout-backend-final.log`. This is not a claim that the entire Python suite or deferred benchmark gates passed.
- App plus frozen worker build: `scripts/build-personal.ps1 -CandidateName playback-layout-20260909-1235 -DataRoot E:\zhaoshangqi\AI\soundseeker-model-kit\personal-data\default`. Release compilation and packaging passed; worker was rebuilt, not skipped. Log `.cache/playback-layout-build-final.log`.
- Frozen worker acceptance: `scripts/verify_packaged_worker.py --portable "portable-candidates/playback-layout-20260909-1235/SFX Desk Personal"`. Report `reports/packaged-worker-2026-09-09-123814.json`: CLAP/UCS/translation, synthetic indexing, source-channel preview contract, exact clip samples, searches/refinement, scheduling/cancellation, backup/restore and model-free persistent search restart assertions pass. `sourceUnchanged=true`, `workerExitCode=0`; persisted result IDs/scores survive restart exactly. This is internal snapshot persistence, not original SoundSeeker ranking parity.
- Frozen full-library reuse: `scripts/verify_packaged_import_usability.py --portable "portable-candidates/playback-layout-20260909-1235/SFX Desk Personal" --qa .cache/import-usability-e7555dd7647943abb0b70a8920148b34 --report-name packaged-playback-20260909-1235.json`. Report `.cache/import-usability-e7555dd7647943abb0b70a8920148b34/packaged-playback-20260909-1235.json`: unchanged import3.819s,157738 files/157518 vectors/220 unsearchable,639 translated facets; same QA generation, `reused=true`, `sourceUnchanged=true`, clean exit. This is unchanged-index reuse, not a new full import throughput benchmark. The worker uses owned QA data, not the actual personal profile. The optional unique report name and exclusive creation preserve the older1045 acceptance receipts.

Delivered candidate: `portable-candidates/playback-layout-20260909-1235/SFX Desk Personal`. Root `Start-SFX-Desk.cmd` now selects it. Its verified `data-location.json` binds the existing `E:\zhaoshangqi\AI\soundseeker-model-kit\personal-data\default`; schema7 is unchanged, no profile migration/reimport is required for this upgrade, and the live personal database was not written by these QA commands. Close the old personal window before using the launcher.

SHA256 receipts:

| Package | App | Frozen worker |
|---|---|---|
| New1235 | `97654e615fbe226c63c353f0ccc836790fb5c555ccd7eecc0d37096ad21a555e` | `5fb3c9580017fe53c2c561a20c4ffc169a138196cf46fba46b4d87599df066e1` |
| Preserved1045 | `c6693e18d82d3f577483a267ea7b5fb139b67dcb3efcd0a0aac4266d2e2e42bc` | `794e13de2652d49c7daa7f0c42ae0503a17c74955a6b87dc2fecffd121d7a76d` |

Old1045 App/worker hashes were rechecked after the new build and remain unchanged. No candidate GUI was launched. Native visual layout, real-device playback and real DAW transfer require user acceptance; this increment does not override that boundary. Unrelated deferred KB benchmark proofs and the larger Full57/R2–R9 work remain open outside this increment.

## User acceptance checklist

- Open from the fixed launcher after closing the old personal window; the existing configured library should appear without another import.
- Ordinary-click a result, then Space twice: pause and resume at the current time, not restart through a row click. Text-field Space must still type normally.
- Inspect a known multi-channel recording: one labelled waveform row per actual channel; no duplicate native seek/progress bar. Waveform clicks seek; volume is still adjustable.
- Drag blank waveform space to select, use handles for boundaries, and wait for selection-ready status. Ordinary dragging inside that selection sends the existing prepared clip to the DAW without Ctrl; Alt dragging moves the selection instead. Verify the actual REAPER item length/channels by listening in the user's environment.
- Browse a sidebar category, then submit the top search: it must search all libraries with relevance sorting. Use the explicit advanced filter/refinement action when a constrained search is intended.
- Compare original and personal AI only with matching query, libraries and preference settings. Identical original AI ordering is an open gate, not an asserted pass.

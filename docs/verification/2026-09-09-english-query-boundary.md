# English screenshot: exact reproduction, not a relevance fix

## Result

The personal app's reported `The spiders fire` search is reproduced at the raw semantic stage. All16 visible result-name prefixes match the supplied screenshot in order. Production keyword parsing returns zero eligible matches, so its equal-RRF hybrid ordering is identical to semantic ordering. Changing to pure semantic cannot fix this particular result list. This isolates the observed bad leaders before keyword fusion or display; it does not establish the original SoundSeeker's effective query/model/ranking contract.

Final executable diagnostic: `scripts/diagnose_english_query_boundary.py`, exit0. Report: `.cache/english-query-boundary-2d72b97bec234fb5a37956454fe50428/report.json`. It uses the existing read-only E snapshot, unchanged CLAP assets, and the same141638 primary vector rows. Assertions cover all16 visible prefixes, zero keyword matches, and exact semantic/hybrid Top16 equality. The comparison is screenshot reproduction, not relevance acceptance.

## Single-variable controls

| Input | Raw semantic leaders | Keyword hits |
|---|---|---:|
| `The spiders fire` | MAFCK FIRE Firework Ground; Samurai Kanata Slice Body In Half; lizard_man_hurt |0|
| `The spiders fire.` | ROBTVox Voice Affirmative01; Voice Affirmative FX01; AI Female Status Report04 |0|
| `the spiders fire` | Static Sweetener Processed; movement_tiny_02_01_long_soft; MAFCK FIRE Hot Iron In Wate |0|
| `the spiders fire.` | CECK FIRE Gas Lighter; WATRFizz Seethe Fizz01; FIRESizz Fuse Burn Very Short Mic01 |0|

Adding the final period to the exact screenshot input changes the normalized text-vector cosine to0.42386147. Lowercasing the period-bearing input gives cosine0.96155268 against its capitalized counterpart but still changes leading files substantially. Laser, robot, armor and fire punctuation pairs are retained as controls in the report; these comparisons are not new judged relevance labels.

Lowercasing alone is not an accepted repair: its Top16 overlap with the preserved original period-bearing query's Top50 is only4; robot voices remain in that lowercase Top16. The original reference's mode/preferences were not captured, so this overlap is only a diagnostic ranking comparison, not proof that a particular normalization is native behavior.

The screenshot is the mint personal app, with hybrid selected and no final period. It is not the requested blue original AI/all/neutral capture. `The spiders fire` also does not preserve the web/silk concept in the original Chinese `蛛丝发射`; skipping translation in this reproduction establishes an additional English-path problem rather than clearing the Chinese translation problem.

## Fresh read-only original history check

`scripts/capture_spider_query_reference.py` now includes the exact no-period input. Fresh report: `.cache/spider-query-reference-a5cc668ca370484391e616a3bece720f/report.json`, exit0. Source history was copied using the existing deny-write/delete read-handle capture into E; only `search_history` and the pinned E audio catalog were queried.

- Chinese query remains row94,248 results, with laser/proton/volley leaders.
- Period-bearing English query remains row93,1155 results, with fuse/lighter/country-fire leaders.
- No exact `The spiders fire` row is present in this history capture. This is not a claim that it could never have been searched elsewhere or without history.
- No original app execution, authentication/trial modification, source-audio access or original database write occurred.

## Bounded native follow-up

Existing static assembly indicates the optional CJK transform at0x142F835F0 copies ASCII-only input unchanged; the first pre-embedding path's CJK cleaner does not establish English case normalization. Case cleanup at0x142F89870 counts alphabetic characters and only calls the lowering helper when the uppercase proportion reaches the pinned constant0.8; this is not an unconditional lowercase rule for `The spiders fire`.

The precise-query reconstruction at0x142F90010 contains additional conditional processing and can return the original text; its internal lowercasing is not proof that its final output always lowercases. No blanket casing/period rewrite is shipped. Actual invocation of these paths and the original's final effective text/ranking remain unconfirmed. An additional constructor disassembly is saved in the first-run cache, not executed. A slow read-only PE-range inspection was canceled and replaced with a bounded in-memory section read; no original executable was launched.

## Delivery boundary

No production source, models, live personal profile, library, launcher or package changed. The only source-script edits are the reproduction diagnostic and the additional history-control input. No new dependencies or downloads, and no C-drive installation/cache were used.

Fresh hashes of the currently selected1530 package remain:

- App: `03049bd6db726b6490cd581aa6a5957f4b0e0769d2a4ce8adb7d52524a9c1161`
- Worker: `98de608e1d31ccfc42b76a773e573e831b46395d38a8ef46f90ce20bda8a41c0`

No full regression or desktop playback/visual test was run for this diagnostic-only turn. User acceptance on search relevance remains failed. A controlled original AI/all/neutral search of the exact no-period input has been requested; do not ask the user to rebuild/reimport/rescan as a substitute.

# Playback performance and retrieval follow-up — 2026-09-09

## Reported symptom and boundary

User says audio is continuous, but the picture looks jerky. Treat this as visible animation/rendering performance, not evidence of audio underruns. Also retain the separate investigation of waveform preparation latency and the unresolved original AI ranking controls from the preceding increment. Baseline is the delivered1235 candidate. Original installation/index, live personal data and original recordings remain untouched. No native GUI/browser, real playback, DAW/OLE/clipboard acceptance or C-drive artifacts.

## Preview preparation measurements

`scripts/benchmark_preview_latency.py` creates an isolated E-drive catalog and deterministic synthetic PCM24 WAVs, then calls the real preview producer once cold and five times warm. It measures FFmpeg subprocess time separately, verifies identical warm results with zero extra decoder calls, and hashes the input before/after. It does not simulate network storage latency or measure native frame rate.

Baseline report: `.cache/preview-latency-0fd8a5a78dae45a3b7b5c90e7216552f/report.json`, invocation log `.cache/preview-latency-baseline.log`, exit0.

| Synthetic source | Cold total | Included FFmpeg | Warm range | Warm decoder calls |
|---|---|---|---|---|
|12s,48kHz,mono|385.09ms|361.61ms|1.75–1.93ms|0|
|60s,48kHz,stereo|172.77ms|107.53ms|1.70–2.29ms|0|
|90s,96kHz,4ch|345.45ms|157.56ms|2.05–2.43ms|0|

All inputs unchanged; all600 peak bins and independent channel counts retained. The first process invocation includes cold startup effects; rows are not a scaling benchmark. No decoder replacement or loss of full-source waveform coverage is justified by these samples, especially after the user's continuous-audio clarification.

## App playback refresh

Previously every source play/resume performed `record_interaction` followed by a full `organization` fetch and root UI state update, even while the organizer was hidden. Five auditions in the deterministic App reproduction produced six organization reads including startup. Playback records are required; full hidden-pane reloads are not.

Fix: keep each interaction write, refresh only if the organizer is visible when the write completes, retain the existing fresh read when it opens, and drop completion/errors belonging to an obsolete API lifetime. The playback callback is stable for the same API/source. No queue batching or lost interaction records.

Tests in `desktop/src/App.playback-performance.test.tsx` first failed for all three intended issues (six versus one read; closed-before-write-completes refresh; stale API error). After the fix, five hidden auditions retain only the startup organization read; opening/visible playback still refresh. Focused App/reference/workbench regression:20 passed in3 files, exit0. Logs `.cache/playback-app-red.log`, `.cache/playback-app-green.log`.

## Waveform animation

The original player uses one SVG path per channel, not thousands of rectangle DOM nodes. The confirmed work is repeated peak validation/path construction and React position-state commits on native `timeupdate`; the playhead cannot advance between those events. Rendering more often without isolating geometry would worsen that cost.

The new clock reads the active audio element's actual `currentTime` on animation frames and updates only the transform-based playhead. Time text is limited to100ms during normal continuous updates; pause/seek/reset force exact refresh. Memoized channel validation/path geometry retains the same peak coverage and amplitudes. Animation cancels on source/API replacement, inactive/pause/end/unmount and hidden documents; main/region offsets and loop wrapping remain correct. It neither starts audio nor extrapolates fictional elapsed time.

Deterministic JSDOM/React Profiler evidence (8 channels ×600 peaks):10 native timeupdates previously caused10 player commits and96000 peak reads; now both are0. Five volume changes plus zoom and a parent rerender previously caused67200 peak reads; now0. Sixty manually controlled animation frames without native timeupdates now produce60 different playhead positions and10 label writes, with no player commits/peak reads. These are workload counters, not measured WebView/native FPS. SVG geometry remains8 paths and0 rectangles in both versions.

Worker focused regression:124 passed in3 files; typecheck exit0. Fourteen new cases cover the above behavior and lifecycle guards. Evidence `.cache/temp/waveform-performance-handoff.md`, `.cache/temp/waveform-performance-before.log`, `.cache/temp/waveform-performance-final.log`, `.cache/temp/waveform-performance-metrics.json`. Independent spec/quality review found no confirmed P1/P2 and independently reran124 tests successfully (`.cache/temp/waveform-performance-independent-review.log`).

## Result scrolling

Previously each distinct result-table scroll position updated the shared App store and submitted a search-tree position update. A synthetic100-event burst caused100 store notifications/100 persistence submissions. A guarded per-column150ms coalescing window now preserves the latest position with0 notifications during that burst and1 publication/submission afterward. Continuous scrolling still makes bounded progress; equal positions are no-ops. These counts are not native FPS or actual disk writes.

App flushes before relevant focus/clone/rehome/collapse/page/node transitions, including similarity-lane to ordinary-search new-column opening, and before API invalidation. The queue checks column epoch, search sequence, node, page, snapshot identity and API lifetime before committing. Pending timers cannot replay obsolete positions into new results.

Twenty new helper/integration regressions; worker focused/adjacent58 pass and typecheck pass. Independent review found no confirmed P1/P2, with10 helper tests independently rerun. Evidence `.cache/scroll-publication-20260909/HANDOFF.md`, `measurements.json`, `green-freeze.log`, `independent-queue-review.log`.

Pre-existing limitation retained, not hidden: queue flush before disposal does not guarantee disk persistence if the unchanged search-tree controller is already writing. That controller drops queued dirty state on disposal; an isolated expected-failing cache-only probe documents it (`teardown-limit.log`). No out-of-order direct-write bypass or broad controller-shutdown redesign was introduced. Idle unmount flush and stale-generation protections pass. This is not a claim of crash/shutdown durability.

## Retrieval A/B: rejected candidate

An opt-in pure eleven-field projection and isolated diagnostic were added, not connected to the service or shipped search policy. All157738 preserved metadata rows contain all11 original values exactly; all157518 vector mappings/hashes were reverified.79562 rows have differing nonempty `sm_keywords` and `search_text`, which the current five-field projection combines by fallback rather than retaining independently. This is a real structural difference, not automatically a relevance fix.

In a controlled same-population A/B (SQLite default BM25 and personal equal RRF, not claimed native weights), `armor` has1612 prefix matches in both projections, with no gained/lost IDs. The original screenshot leader moves from rank3 to5 in this experiment's hybrid result, and the original saved50 overlap stays1/50. The literal Chinese query and its held-constant captured local translation have0 lexical matches in both arms; its original Bodyfall03 remains rank40772 with primary eligibility. These experimental ranks are not a fresh native/GUI measurement.

The separate lexical-gate hypothesis also fails: actual original FTS exact/prefix match sets equal the owned ones (1517/1612 primary IDs); Sabre legitimately matches preserved `derived_ucs_subcategory=ARMOR`. Sorting only those lexical candidates by the same CLAP scores still places Sabre ahead of FullPlateStepWalk; the original Crossbow second-place file is twentieth. Thus replacing projection or applying a simple keyword gate cannot honestly be presented as resolving these controls.

Decision: do not integrate the worse/unsupported candidate, change fusion weights blindly, rewrite the user's Chinese typo, rebuild the personal index or disturb working path-keyword search. Exact original query preprocessing/translation, active weighting and final score transforms remain unresolved. This experiment narrows the explanation without pretending that automated agreement is human relevance accuracy.

Evidence: `.cache/retrieval-projection-8e7a31985bfd/FINDINGS.md`, `ab-01/report.json`, `original-gate-verification.json`, `handoff-manifest.json`. A/B inputs unchanged. New diagnostics/projection tests:38 passed; parent combined these with real preview identity regression:58 passed,42.71s, exit0 (`.cache/playback-performance-python-final.log`). No existing Python production file changed in this increment.

## Delivery verification

Parent final full frontend: `npm.cmd --prefix desktop run test:run -- --maxWorkers=2`,961 passed in50 files,124.29s, exit0 (`.cache/playback-performance-frontend-final.log`). Expected existing JSDOM media pause warnings do not represent native listening. Parent focused Python58 pass is recorded above, not a whole-suite claim.

App plus frozen worker build `scripts/build-personal.ps1 -CandidateName playback-performance-20260909-1418 -DataRoot E:\zhaoshangqi\AI\soundseeker-model-kit\personal-data\default` completed exit0. Log `.cache/playback-performance-build-final.log`. Both frontend and worker builds ran; Rust release compilation passed with only informational linker-library creation output. Worker bytes remain identical to1235, consistent with no change to its reachable production logic.

Frozen-worker acceptance: `scripts/verify_packaged_worker.py --portable "portable-candidates/playback-performance-20260909-1418/SFX Desk Personal"`, exit0. Report `reports/packaged-worker-2026-09-09-142117.json`. Real packaged CLAP/UCS/translation and synthetic preview/clip/index/search/cancellation/backup assertions pass. Input unchanged and persistent search restart returns exact saved IDs/scores; this is internal persistence correctness, not original SoundSeeker ranking parity. `desktopControlled=false`, `dawDropTested=false`.

Existing-library reuse acceptance: `scripts/verify_packaged_import_usability.py --portable "portable-candidates/playback-performance-20260909-1418/SFX Desk Personal" --qa .cache/import-usability-e7555dd7647943abb0b70a8920148b34 --report-name packaged-performance-20260909-1418.json`, exit0. Report `.cache/import-usability-e7555dd7647943abb0b70a8920148b34/packaged-performance-20260909-1418.json`:157738 files,157518 vectors,220 metadata-only,639 translated facets, same QA generation, `reused=true`, `sourceUnchanged=true`, clean exit. Sample reuse8.779s while packaged-model acceptance ran concurrently; not comparable to the earlier isolated3.819s sample and not evidence of improved import speed. Actual personal profile not used for worker QA; GUI not launched. Previous acceptance reports preserved.

Root `Start-SFX-Desk.cmd` now selects `portable-candidates/playback-performance-20260909-1418/SFX Desk Personal`, bound through `data-location.json` to the existing `personal-data/default`. No migration or reimport is required. Close the previous personal window before opening the fixed launcher. New App SHA256 `c1b7c9baedb3f6495161c50188fa989c1faaa625eeea994ae0dd7b9647951412`; worker SHA256 `5fb3c9580017fe53c2c561a20c4ffc169a138196cf46fba46b4d87599df066e1`. Preserved1235 App SHA256 `97654e615fbe226c63c353f0ccc836790fb5c555ccd7eecc0d37096ad21a555e` and identical worker hash rechecked after the new build.

User acceptance: play a known file and check continuous cursor movement; pause/resume and region playback must preserve position. Scroll results, switch columns/searches and return to verify final position. Inspect a multichannel waveform, change volume/zoom, and confirm no visual freeze. Real REAPER dragging/listening remains manual acceptance. No pixel-perfect or native-FPS claim.

Native visual smoothness requires user acceptance; automated operation counts must not be presented as measured native FPS. Full57/R2–R9, unrelated deferred KB proof gates and exact original AI ranking remain open.

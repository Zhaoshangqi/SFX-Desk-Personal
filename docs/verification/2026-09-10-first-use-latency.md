# First-use search and waveform latency

Date: 2026-09-10. Status: scoped validation complete; fixed launcher selects1040 candidate. Manual desktop acceptance remains open.

## Scope and safety

- Existing dependencies only. All changed code, derived caches, QA profiles and candidate output remain on E. No original SoundSeeker installation/index, source audio or production personal database was modified.
- Schema8, ranking algorithm, complete candidate membership, translation rules, UCS models and clip/source identity contracts remain unchanged. No approximate-vector search, truncated candidate set or reduced waveform channel count.
- Added-library behavior was investigated read-only for the next phase, not rescanned or repaired in this phase.

## Implemented paths

- One delayed, cancellable startup worker prepares the text encoder, Chinese translator and search caches. It never calls a user search or creates synthetic search nodes/history. Empty catalogs do not load AI models. Foreground AI/scan requests cancel remaining warmup work; completed verified models remain reusable. Initialization is synchronized, including foreground/warmup races.
- Warmup failures are contained and exposed through health. Normal foreground lazy initialization remains available. Closing waits for admitted warmup callbacks before shared cache teardown; a native model call cannot be interrupted mid-call.
- The preview RPC supports a waveform phase without a playback URL, followed by a source-identity-bound complete phase. Exact original multichannel peaks are shown before proxy conversion. The second phase reuses those peaks; existing complete-cache hits require only one RPC.
- Frontend selection/zoom and audition intent survive the phase transition. Empty/stale URLs never play; source/API changes cancel owned work. An invalid complete response does not remove a valid earlier waveform. Unsupported direct-reader codecs fall back to the previous full-preview path.
- Review fixes bind the expected source identity inside the decoder helper before any cache publication, and bound read chunks independently of waveform output-bin count while preserving the original bin maxima exactly.

## Source profiling

Isolated owned copy `.cache/first-use-20260910`, 141638 searchable candidates. Seven runs compare exact top50 IDs, filenames, component/fused scores, translated text and complete result counts: parity passed. This is not a full-library human relevance assessment.

| Query | No startup warmup, first query of its kind | After startup warmup | Repeated after warmup |
|---|---:|---:|---:|
| armor | 7.44s | 0.91s | 0.27s |
| 蛛丝发射 | 5.14s | 0.93s | 0.26s |
| FPS游戏中主角修甲时铁板与衣服接触摩擦声 | 3.43s | 1.84s | 0.29s |

Warmup dispatch took 1.8ms and background preparation 9.54s in this run. Preparation is shifted away from the first user query, not eliminated; the first new long Chinese sentence still needs translation. These are single-machine, sequential samples with OS cache effects, not p95 or zero-latency promises. The earlier heavily loaded source run is retained as raw evidence but excluded from this comparison.

Evidence: `.cache/first-use-20260910/before-warmup-quiet.json`, `after-warmup.json`, `after-warmup-preparation.json`; `.cache/first-use-quiet-baseline.log`, `.cache/first-use-warm-profile.log`.

## Added-library diagnosis

The actual profile contains an imported Boom library and an added Air library. Air has36 files,36 finite normalized512D vectors and36 UCS top5 results; its scan job completed36/36 with zero failures. All36 appear in text/semantic search projections. This disproves a universal failure to index newly added audio, but does not identify the user's unspecified failing folder.

All36 Air records have empty description/keywords/vendor/collection fields. The new scan path reads technical audio information and runs AI/UCS, but does not extract embedded BWF/iXML/Soundminer text tags. Imported SoundSeeker records already carried text metadata. Source tags were not read, so this is not proof that these particular36 files contain tags that were lost. A UI fake-interface check also confirms that indexing completion does not automatically refresh UCS facets.

Next phase: verify the user's failed folder; add bounded metadata extraction with provenance, fallback and error reporting, plus completion-driven library/UCS refresh and incremental reindex verification. No full-library rebuild is justified by the current evidence.

Evidence: `.cache/new-library-triage-20260910/REPORT.md` and `WAVEFORM_REVIEW.md`.

## Frozen package comparison

Built side-by-side candidate `portable-candidates/first-use-20260910-1040/SFX Desk Personal`, bound to `personal-data/default`. PyInstaller, TypeScript/Vite and offline release Rust build succeeded. No Rust production source changes; native full tests were not rerun. The linker emitted its usual library/export creation notice, not a build failure.

- App SHA256: `27894c585e5f88b2940a7b15390933f00944e37aec2a4c4e6acbcd9d2e817fe6`.
- Worker SHA256: `8ff038ba9e64213bb0dacf7f65b3d28c1d6577b9d15da1fc929acebe51fdd08e`.
- Old1925 and new1040 frozen workers each ran against separate owned copies with no preview caches. Source network audio was read only. New worker reached warmup ready8.12s after initial health, with all three stages completed and no errors.
- Frozen first-query samples, old without startup preparation vs new after preparation: armor6.62→0.99s; English1.07→0.71s; FPS Chinese7.37→1.95s; 蛛丝发射1.59→0.97s. Query order differs from the source table: FPS is the first Chinese query here, so it bears the old translator load cost. Four new repeated200-row requests took0.27–0.56s.
- Exact old/new top50 full rows, scores, translated text and total counts matched for all four queries. Screenshot controls also passed. No approximate ranking, fewer candidates or score changes were used to obtain the timings.

| Source fixture | Old wave and audio together | New first waveform | New audio complete |
|---|---:|---:|---:|
| 581, mono1.98s | 0.308s | 0.108s | 0.292s |
| 1038, stereo20.44s | 0.508s | 0.183s | 0.352s |
| 35, mono122.75s | 0.687s | 0.599s | 0.781s |
| 3176, four-channel78s | 1.521s | 1.119s | 1.337s |
| 154991, stereoAIFF5.88s | 0.271s | 0.071s | 0.258s |

All five first-phase waveforms arrived without a playback path. Their exact per-channel arrays, duration and source rate match the pre-change evidence; completed playback PCM hashes/rates/frame counts match too. Source hashes/size/mtime remained unchanged; no owned partial files remained; both workers exited cleanly. Cached full previews bypass the second phase (measured repeats19–99ms).

Tradeoff: first-waveform latency improved for these five samples, but total playback preparation is not uniformly faster: fixture35 increased by94ms. First phase may read network audio before complete conversion reads/stages it again. Neither timings nor OS/network cache conditions support a universal percentage or p95 claim. The known pre-existing MP3 duration-mismatch case was not counted as a successful real-audio case.

Evidence: `.cache/first-use-packaged-20260910-old/packaged-report.json`, `.cache/first-use-packaged-20260910-new/packaged-report.json`, `.cache/first-use-packaged-comparison.json`, `.cache/first-use-build.log`.

## Regression evidence and limits

- Search/warmup/translation/worker group:213 passed. Final warmup/startup/external-reference group after the reviewed model-lock guard:44 passed in a unique temporary directory. Models verified by a cancelled warmup are reused; external-reference first searches now use the same lock.
- Final waveform/identity/staging/cancellation/service-concurrency group:100 passed. Independent waveform review/fix checks:35 passed, including the three prior failures. Fixed chunk-size tests preserve float32 peaks across bin/block boundaries for1/2/4/16 channels.
- Frontend full run:988 passed,6 failed across4 suites (five5s timeouts and one search-count assertion). All four failed suites rerun unchanged with one worker:80/80 passed. The changed frontend/playback suites had also passed249 tests. This is not a claim that the parallel full suite was entirely green or that heavy-load timing instability is resolved.
- A separate agent initially reused an active pytest temporary directory:34 tests passed but10 setup errors resulted from WinError32. Those errors were not counted as a pass; final44-test verification uses a fresh directory. No production files were changed to conceal the test setup issue.
- Existing ownership test `test_service_initialization_failure_does_not_leave_a_live_lease` still expects `no such table` for a missing database; schema8 read-only opening instead reports `unable to open database file`, before startup warmup. It was left unchanged, so this round does not claim a fully passing backend suite.
- Indexing still owns its independent model verification/runtime; cancelling warmup cannot interrupt an already admitted native/hash call. Rare startup/scan overlap and metadata extraction belong to the next added-library phase. No claim of immediate cancellation inside native inference.

Final packaged synthetic verification passed with exit0: `reports/packaged-worker-2026-09-10-104530.json`. The new package scanned one valid and one deliberately broken fixture, generated the valid fixture's CLAP vector and UCS result, reported the deliberate failure, passed exact source-sample clipping, scoped/reference searches, cancellation/owner checks, saved-search backup/restore and no-model search-tree restart. Original synthetic sources remained unchanged. This verifies functioning CLAP/UCS generation, not classification correctness for real added libraries.

Publication: `Start-SFX-Desk.cmd` selects the1040 candidate, whose sidecar points to the same existing `personal-data/default`. Schema8 unchanged; no migration or actual-profile writes were performed. The old1925 package remains available; unlike older schema7 candidates, it uses the same schema8. No personal application was killed or automatically launched. No native GUI frame-rate, device listening or real REAPER drop acceptance has been performed this round.

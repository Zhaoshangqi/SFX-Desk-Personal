# Playback controls, compact history and startup

## Scope and confirmed faults

- Ordinary transport previously ignored a selected waveform range. A focused button could consume Space as its own activation, so Clear could erase the selection instead of playing it.
- Selected playback now uses the prepared bounded audio, restarts from its beginning on each start, and stops at the end unless Loop is explicitly enabled. Pausing does not immediately restart; the next start begins at the selection start. Range edits stop both streams. A pending or invalid range cannot fall back to the full file.
- Space owns play/pause on ordinary buttons and checkboxes, including controls nested in history treeitems. Text editing, menus, dialogs and other exclusive keyboard widgets retain their input semantics. Repeated Space and browser keyup activation are suppressed. Enter/click remains available for toolbar actions.
- Independent review also reproduced a delayed region `ended` event clearing the newer whole-file playback state. Guard completion by current playback target, element and intent epoch. The new regression failed before the guard and passes afterward.
- The previous native package reproduced the Clear-focused Space fault with a real 0.2–0.65 second clip: isolated QA report `library-progress-ui-0ac46804a1594642a9ec2ab7e2021c6c/report.json` under `.cache/library-progress-packaged-20260910T054342Z-de6b49c4a615/data`.

## Toolbar audit

| Control | Behavior and boundary |
| --- | --- |
| Play / Pause / Space | One transport; selection takes priority. Ordinary whole-file pause/resume still resumes its position. |
| In / Out and waveform selection | Numeric and pointer controls maintain the same bounded range; changing it pauses playback. |
| Play selection | Starts the prepared selection at its beginning, never the main audio. |
| Stop | Stops both audio elements and returns to the selected start, or file start without a selection. |
| Loop selection | Repeats only the bounded region when checked; Space does not toggle the checkbox. |
| Zoom selection / Full waveform | Changes waveform view, not audio content. Full view preserves selection. |
| Clear selection | Clears the range and stops playback; does not modify the source file. |
| Drag selection / Copy clip | Requires a valid, prepared clip token and native transfer support. Disabled controls now explain missing prerequisites. |
| Drag original | Requires an available source and native file-transfer support; it is a drag target, not a click-to-send action. |

Transfer callbacks are implemented, not decorative placeholders. Source and native transfer unit coverage is separate from successful acceptance by a particular DAW. This round does not replace the user's clipboard or drag into their REAPER session.

## Search history

- Keep the history above the category/path/library tabs, within its existing independent 200px allocation; keep all four workbench regions.
- Saved entries are 28px single rows: mode badge, title and exact right-aligned count. Secondary actions have a separate inline `⋯` entry; hovering it or focusing an action reveals icons. Hovering the name itself must not reveal covering controls. The entry adds no dialog or extra row; all result information is already visible.
- Retain all restore/refresh/rename/new-column/delete callbacks and parent-child relationships. Rename and save/error/retry states remain visible exceptions instead of being hidden to meet a compactness target.
- At 180/210px sidebar widths, focused icons scroll within their own action strip so they are not clipped. Focus must not activate a search. Six source-geometry size combinations and 600 focus checks pass; native geometry is checked separately.
- Detailed changed-file/evidence handoff: `.cache/compact-history-20260910/handoff.md`.
- Final native empty-history QA found that the earlier whole-row-hover reveal intercepted clicks on the history title. V2 failure is retained in `library-progress-ui-226dcc1a6d36488da03bc0091af1ef95/report.json`. Fixed the product instead of forcing a test click: separate the inline tools entry, preserve a contiguous pointer path into its buttons, and test title hit-testing plus stepped mouse movement. This correction supersedes the earlier handoff's whole-row-hover description.

## Startup change and measurement boundaries

- Python previously imported SciPy's signal stack before any material browse. Load it only when actual resampling is needed, after same-rate and validation shortcuts. The first real resampling pays that deferred import cost.
- Native setup prestarts the existing single-flight worker connection on a blocking-task thread before WebView construction, without waiting for it. It sends the existing handshake only, no synthetic search or metadata scan. A failed prestart remains retryable on the next real request.
- No changes to search eligibility, ranking, workspace scope, identity verification or database schema. Do not fabricate stale initial rows to claim instant startup.
- Isolated large-catalog comparison: two fresh processes per version with OS cache not flushed. Import median **772.7 → 156.1 ms**; import/construction/first browse median **2158.5 → 1483.1 ms**. Full ordered membership (141,858 eligible items), rank bytes, member signatures, first/second/last pages and workspace options match. This is backend timing, not window-first-paint or a p95 guarantee.
- Preserve the earlier unexplained **14,847.3 ms** first-browse outlier in the evidence; it is not included in the paired two-sample comparison. Do not imply all startup variance is solved.
- Evidence and reproducible verification: `.cache/startup-scipy-lazy-20260910/verification.json`, `probe.py`, `verify_evidence.py`, before/after JSON and `historical-outlier.json`.
- Old packaged first DOM-observed material row: **4500.0 ms**, three synthetic fixtures, one sample. Includes owned-process/CDP attachment overhead and unflushed Windows/WebView cache; not a large-library cold-start result. Report `library-progress-ui-f5ebcd4191dd4f0eb83a329755e967ec/report.json` under the isolated QA profile.
- Additional alternating old/new native runs on the same three-file profile: old **7969, 3562 ms**; new V2 **2516, 2453 ms**. All four display three real rows and pass identity/source/cleanup checks. Report suffixes: `75a38f342d534655aa4089ef6409e619`, `624ceee61e3446d6b14161e5ac3b460b`, `ed6bc8241ea74f238fb9dea43c98a94c`, `77054f8b4d2c43478edb7f8d35ff0f8d`. Retain the wide old-version variance; two samples do not establish a p95 or a guaranteed production startup time. V4 has the same startup code with a further history mouse-interaction correction.

## Source verification so far

- Player: red-green tests including three independently reproduced nested-history Space failures; final 235 tests in eight suites and typecheck pass.
- Lazy import: 18 tests pass; 115 related tests pass. Same-rate fast path and 12 up/downsample dtype/rate combinations match the previous output byte-for-byte.
- Rust: two focused prestart tests and 85 worker tests pass. New tests verify one reused connection, no synthetic business requests and asynchronous setup ordering.
- Broader targeted Python run: **284 passed, 1 failed**. Existing `test_external_reference_retains_completed_verification_before_cancel_checkpoint` expects cancellation before `_filters`, while current search calls `_filters` before model verification. Reproduced with eager SciPy already imported (1 failure in 1.88 seconds); this turn does not change that path. It is not a green full-backend regression.
- Own Rust files pass rustfmt. Repository-wide format check reports unrelated existing formatting in worker scheduling files; not changed here.
- Complete frontend after the separate tools-entry correction: **66 files / 1290 tests pass**, 122.14 seconds (`.cache/player-history-frontend-v3.log`). Typecheck and Vite pass in the final V4 build. Native verifier safety/geometry self-tests: **42 pass**. Source geometry additionally checks the final 3px pointer bridge; the full test run is not a separate rerun after that CSS-only adjustment.
- An integration test previously expected late whole-file autoplay despite user range edits. It now verifies no late autoplay and explicitly starts the prepared region while retaining selection, multichannel geometry and zoom assertions. The initial concurrent full run also timed out in reference preparation before handoff assertions; unchanged reference tests pass in the targeted run and final full run. This is not a claim that all test timing variance is fixed.
- Packaged archive inventory confirms `sfx_model_kit.audio`, `scipy.signal._signaltools` and `_upfirdn` are retained. Actual first-use 44.1kHz SciPy resampling is source-subprocess tested, not an additional native classification run in this round.

## Integrated acceptance

- Native v1 passes controls, real clip preparation, path/library navigation, workspace grouping, index-progress refresh, result interactions, thumbnails and 1920x1024/1440x900/1280x900 geometry. Report `library-progress-ui-ad03dfc88b254beabaa6d3f1267a47ac/report.json` under the isolated QA profile. Selected starts both report time 0; natural end stops, real loop wrap is observed, Stop returns to 0.200s, Zoom/Full/Clear pass. Source hashes unchanged, cleanup exit 0, no remaining owned PIDs. Screenshots visually inspected.
- V2 includes the delayed-ended ownership fix and passes the same complete native checks in `library-progress-ui-27361bacd22b4abca982b830820fe677/report.json`. Source hashes unchanged, cleanup exit 0, no remaining owned PIDs. V4 includes the history title-click correction; its final acceptance follows below.
- All caches and generated outputs stay on E. Real personal data, original SoundSeeker installation/indexes and source audio are not runtime-opened or modified by this QA. Synthetic malformed iXML deliberately produces a partial scan failure; the footer must expose it rather than mask it as success.

## Final V4 acceptance and delivery

- Final source geometry: `.cache/workspace-source-geometry-bb0ab0aad22c45acabfadd167443b97a/report.json` passes all six sizes, title center hit-testing, stepped pointer movement from tools entry to actions, and keyboard focus checks. This is source-only verification, separately from native desktop.
- Final empty-history native report: `library-progress-ui-c56be365cc65454782aded511495ba7d/report.json`. Real mouse click on the last title works; delete the last synthetic root, all three materials remain; reload from empty durable history again shows all three. Reload may create a new catalog history node; this test does not promise history stays empty forever. Screenshot visually inspected.
- Final comprehensive native report: `library-progress-ui-0216335e3b2f41969493f0e50881f45b/report.json`. Player controls, genuine bounded clip, loop wrap, pointer-safe history, path/group navigation, metadata/vector/UCS progress refresh and all three viewport layouts pass.
- Final first-material observation: **2718 ms**, three real synthetic rows, report `library-progress-ui-8f5ef0887ffd4f22a221b380e2b4f66d/report.json`. Same measurement limitations as earlier; one final-package sample, not a production large-catalog guarantee.
- All final native runs: `passed=true`, source hashes unchanged, cleanup exit 0, no remaining owned PIDs. All three reports live under the same isolated QA profile documented above.
- Candidate: `portable-candidates/player-history-startup-20260910-v4/SFX Desk Personal`. App SHA256 `ecb63ee91304ea6ce7a0bc14322a3bcf5a3b480633135b5083044d86b6706b00`; newly rebuilt worker SHA256 `4be6e3ae5f08a53c5fbc7ef3de4df9b3c0078cd4efe5d833d25686a4baaa7a67`.
- `Start-SFX-Desk.cmd` points to V4. Sidecar remains bound to the existing E-drive `personal-data/default`; no schema change, forced restart or reimport. README and package instructions updated. Earlier candidates retained, not overwritten.

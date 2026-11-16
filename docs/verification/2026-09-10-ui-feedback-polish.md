# UI feedback / interaction verification

Scope: presentation and interaction fixes only. Original SoundSeeker, its index, source audio and actual personal profile are not mutated by the harness. The already running 1135 app (PID48256 at inspection) is left running. No installs or changes to ranking, model, database schema or metadata extraction.

## Reproduced and fixed

- ResultPane used only `results.length` / library presence for empty state. It showed no matches before a pending first query resolved and after failed requests. Distinguish pending, failure, initial browse and confirmed empty response; retain existing rows with an explicit pending label.
- Native drag set a shared moved flag; a drag ending outside a row could leave it set until the next click, suppressing Enter activation. Keyboard Enter now clears stale pointer intent while a drag-generated click remains suppressed.
- Result rename submitted on every Enter, including IME candidate confirmation. Guard composing/keyCode229 events and keep the input open until a deliberate Enter.
- Add page-local arrow/Home/End audition with focus and nearest scrolling; ignore modified/composing keys and avoid restarting at boundaries. Existing Space listener owns play/pause, and drag transfer callbacks are unchanged.
- Long snapshot instructions are default-collapsed, bounded out-of-flow help with Escape/focus handling. Do not drop persistence/retry caveats or hide current errors.
- Index progress used incomplete discovery as a proxy for running and rendered indeterminate bars for inactive unknown stages. Animate unknown progress only for the current active stage; stopped/queued/inactive stages keep unknown counts without a running animation.
- Older completed jobs move into native collapsed history; latest and all active/paused/failed/cancelled jobs remain exposed. Polling does not reset history expansion or focus.

## Automated evidence

- Result regression red: `.cache/ui-polish-results-red.log`, six failures / six passes. Green: `.cache/ui-polish-results-green.log`,12/12.
- Progress red/green evidence: `.cache/ui-polish-progress-20260910-935d2c-*`; final49/49 and typecheck pass. Intermediate native-summary Enter simulation failure was corrected in the test, not with duplicate browser key handlers.
- Interaction suite: `.cache/ui-polish-interactions.log`,71/71 across six suites.
- Initial full frontend run overlapped the agent's red tests:53 suites1055 passed, IndexProgressPanel18 failed. This is not the final acceptance run.
- Stable implementation full frontend run: `.cache/ui-polish-frontend-final.log`,54 suites1073/1073 in267.92s.
- Independent review then found two additional issues: keyboard scrollIntoView can hide the selected row behind the sticky header, and a pending live announcement should not live under its own busy container. Added26px scroll padding and a persistent status outside busy row content. Review red3 failures then63/63 focused pass (`.cache/ui-polish-review-red.log`, `.cache/ui-polish-review-green.log`). Final integration172/172 across10 suites (`.cache/ui-polish-final-integration.log`,56.54s). The entire54-suite run preceded these final two fixes; it was not repeated after them.
- Final verifier safety self-test11/11 (`.cache/ui-polish-ui-selftest-final.log`). Independent reviewer confirmed both fixes and no further issues within the exact reviewed scope.

## Build and native evidence

Final candidate `portable-candidates/ui-feedback-20260910-1255/SFX Desk Personal`; strict TypeScript/Vite and offline release build passed (`.cache/ui-polish-build-final.log`). Intermediate1245 remains unpublished.

- Final app SHA256 `ee8bad9f223ab3b47a2b0e28d46573ceac4ea836309ba458bb52c5acc58c9a78`; intermediate1245 was `a9a8986280878a9b820f5a432cc27bc1c769dfa80b2f0da9da8699bc25de2043`.
- Frozen worker SHA256 `8184e7e4628808b2e16e952f837f9d3c7041fc24564ebebc892ef91e8d8a0abd`, identical to1135. This is a UI-only package built with SkipWorker.
- Sidecar binds `E:\zhaoshangqi\AI\soundseeker-model-kit\personal-data\default`; schema8 unchanged.
- Existing native UI verifier extended with opt-in result interactions, requiring three owned matching fixtures and existing progress history. All original profile/path/network/process ownership checks remain.
- First native run: `.cache/library-progress-packaged-20260910T033354Z-209eb2189175/data/library-progress-ui-d9e841ef2eab471796c05d37bdcd6b97/report.json`. All UI checks/source hashes passed, but first cleanup exceeded the five-second process-exit wait. Overall report correctly remains failed. Subsequent cleanup confirmed no remaining owned processes; actual app PID48256 unchanged. Repeat is required, not papering over this result.
- First-run screenshot07 visually inspected: help does not overlap the footer/player or resize the results; Chinese text readable; selection and waveform visible. 1440x900: results620.609px,player148px,footer31px before/after help. Native arrow/Home/End, Space and native history Enter/Space/poll-focus checks passed.
- Unmodified1245 rerun passed completely (`library-progress-ui-7ef242facf344152a3bde2727791d13b/report.json` under the same isolated data directory), including process cleanup. No production change was made to mask the first cleanup timeout.
- Final1255 report: `.cache/library-progress-packaged-20260910T033354Z-209eb2189175/data/library-progress-ui-7f7f2e35354445b585cca7e3b4b167d3/report.json`; `passed`, `uiChecksPassed`, `sourceUnchanged` true. App/worker hashes match the final package. Real result keys and Space passed; with the actual three-row table constrained to82px, End/Home preserved first-row visibility below the sticky header. Help geometry unchanged, history native Enter/Space and poll-focus passed, actual facet refresh confirmation and selection/draft/player preservation passed. Owned processes all exited, exit0, no deadline/monitor errors. Final screenshot05 also visually inspected. The red malformed-iXML warning is an intentional fixture, not an actual personal-library failure.

## Limits

Published after final gates: `Start-SFX-Desk.cmd` now resolves to1255; target existence, exact final app hash and default E-drive data binding verified.1135 remains available. No user app was launched or forcibly closed by this publication.

No full backend/large-library ranking benchmark rerun; ranking implementation and frozen worker unchanged. Native tests use three tiny generated audio fixtures, muted transport and one isolated incremental scan. No claim of native-device listening, sustained animation FPS, all Windows IMEs, REAPER drop acceptance or every application bug resolved. The detail panel still shows original English UCS labels in this fixture; broader translation of detail fields is a separate follow-up, not silently changed in this patch.

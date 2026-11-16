# Visible blue-gray workbench acceptance

## Delivered scope

- Reorganized the approved four-region workbench: bounded permanent history/navigation on the left, visible refinement and compact waveform results in the middle, grouped file details on the right, multichannel preview below.
- Charcoal/slate surfaces and soft-blue controls replace green across the workbench, library management, organizer, studio, and waveform styling. No fabricated library artwork was added.
- Global search remains an explicit all-library root search. Separate result refinement retains its parent scope. Applied-filter chips represent executed conditions, not unsubmitted edits; removing a library also removes its dependent path.
- Common filters and file locations no longer depend on disclosures. Results count and actions share one header; selection actions share the breadcrumb row. Dedicated top-level library/index, batch-search, organizer, and studio workspaces replace the nested management panels. Specialized result help, historical job details, and external-reference selection remain purpose-specific controls.
- Footer metadata/vector/UCS counts remain visible. Shared App-root index actions preserve pending guards and failures across page switches. Sidebar history has a 200px maximum, independent scrolling, and capped deep indentation.
- Source audio, original SoundSeeker, original index, actual personal profile, models, retrieval algorithms, Python worker, and Rust code were not modified. No installation, Git commit, or automatic user-app restart.

## Frontend and review

- Initial new-workbench tests failed as expected before implementation. Changed presentation-contract assertions now navigate the explicit workspaces or expose a history node's inline actions without weakening parent-scope, cancellation, owner lifetime, persistence, or transfer assertions.
- Focused final history regression: 33/33, `.cache/visible-workbench-tree-review-final.log`.
- Final full frontend run: 59 suites / 1151 tests passed in 101.37s, `.cache/visible-workbench-full-final.log`. Earlier runs and their failures remain in the task logs; no timeout relaxation was used.
- Typecheck passed independently and again as part of the final production build. Native harness safety/geometry self-tests: 18/18, `.cache/visible-workbench-harness-selftest-final.log`.
- Independent static review identified history clipping, cumulative branch indentation, and lost index-action ownership after page navigation. All three were fixed and re-reviewed with no residual P1/P2 findings. Shared pending/error navigation and compact-result-header tests passed red-to-green.

## Packaged native acceptance

Candidate: `portable-candidates/visible-workbench-20260910-ui2/SFX Desk Personal`.

- Built with `scripts/build-personal.ps1 -SkipWorker`; frontend and offline optimized native build passed. Log: `.cache/visible-workbench-build-ui2.log`.
- App SHA256: `0423060c445ba5ffb518ea8031fa5391c653adb9a069eeb123352c2a3ac00691`.
- Worker SHA256: `ed6af385f95f12e5c499fa35310e333ef7ba808dcd6240f6c67e334db67c9544`, identical to the previously published `path-browse-20260910-1417` package.
- Shipping `data-location.json` retains the existing E-drive `personal-data/default` binding. QA instead used the explicitly verified isolated `.cache/library-progress-packaged-20260910T054342Z-de6b49c4a615/data` profile and its three small synthetic audio files.
- Final report: `.cache/library-progress-packaged-20260910T054342Z-de6b49c4a615/data/library-progress-ui-975a20cf69b84d6783cecb76135fcaee/report.json`. `passed`, `uiChecksPassed`, `sourceUnchanged`, and worker identity verification are true; error is null; owned process cleanup exited 0 with no remaining owned PIDs.
- Final run log: `.cache/visible-workbench-native-ui2-final.log`. The initial ui2 attempt stopped because the harness still looked for an old checkbox caption, not its unchanged accessible label. Corrected only that selector and reran the same binary; failed report `library-progress-ui-fffb2214d037468d8f4f6184c3f2d9af/report.json` is retained with clean source/cleanup evidence. No UI assertion was removed.

Verified real desktop behavior:

- 1920x1024, 1440x900, and 1280x900 layouts: no page-level overflow or region overlap; all common filters visible. Measured central table heights were 593px, 437px, and 410px respectively. History stayed 200px and the footer 31px; bounded table scrolling did not move the page or sibling regions.
- Library/index and batch page navigation preserves mounted result DOM, order, draft queries, selected file, paused audio identity/position, and return-button focus during polling. Navigation itself does not make additional search/preview requests.
- Native waveform thumbnail data matches rendered SVG paths; row selection/audition, keyboard Arrow/Home/End focus, Space playback/pause, and result help focus/geometry passed.
- Directory, library, and all-resource browsing each returned all three fixture files with fresh scope, not stale categories, query text, or result parents.
- A real isolated incremental scan exposed all seven stages: discovery, metadata, model preparation, vectors, UCS, index save, and UI refresh. Refresh completion was not shown before actual facet data returned. Existing fixture classifications did not change during this reuse scan; `categoriesChanged=false` is expected. Malformed iXML in the deliberate bad fixture remained a visible partial failure rather than fabricated success.
- Visually inspected the final 1920x1024 and 1280x900 workbench captures, batch workspace, and refreshed index page. Uniform synthetic tones legitimately appear rectangular in thumbnail waveforms; these are not placeholder/fake waveforms.

## Delivery and limits

`Start-SFX-Desk.cmd` now selects this verified ui2 candidate. Previous packages remain available. The user should normally exit the old window and reopen this launcher; no re-import or rescan is required.

This is a layout/interaction delivery, not a claim of pixel-identical SoundSeeker behavior or improved retrieval ranking. Native tests used only three isolated fixtures, not the actual large audio library, audible listening, or a fresh REAPER drop. Deep-tree overflow fixes received component/static review; the native run used the existing QA search history rather than fabricating 32 nested branches. No full Python/Rust regression is claimed because their implementation was unchanged.

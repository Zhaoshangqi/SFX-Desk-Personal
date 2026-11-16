# Result waveforms and workbench hierarchy

**Goal:** Add actual waveform thumbnails to the central results as requested in the supplied SoundSeeker screenshot; simplify the existing four-region workbench rather than redesign it.

**Architecture:** Small aggregated real peaks, separate cancellable thumbnail worker lane (not the player media lane), disk-cache reuse and an API-owned frontend queue/cache. Only visible rows request thumbnails; no full-page eager decoding, fake waveforms, auto-play side effects or source writes. Existing bottom multichannel waveform remains the precision editor and DAW gesture surface.

**Status:** Complete and published1342 side-by-side. Full frontend1095, scoped Python245 and Rust worker84 pass; actual frozen-worker/native UI acceptance and1280/1440 screenshots pass. Unrelated existing full-Rust schema8 fixture collision explicitly deferred in verification notes. Original installation, real profile and source audio untouched by QA.

- [x] Add isolated thumbnail RPC, scope and read-only extraction/cache tests.
- [x] Add visible-row thumbnail scheduling/rendering and cancellation tests.
- [x] Integrate compact columns and consistent Chinese classification/detail information.
- [x] Verify regressions and actual packaged thumbnails/keyboard/drag intent/layout using isolated profiles.
- [x] Publish side-by-side only after gates; preserve default profile and existing package.

Acceptance: thumbnails derive from real source peaks, not filename/random patterns. No audio preview conversion solely to draw a row. Thumbnail work must not queue ahead of selected preview/search. Scroll-away cancels obsolete work, identical visible IDs deduplicate, memory caches are bounded and expire. Thumbnail interaction belongs to the existing row selection/drag; no competing crop/seek gesture in the small view. Error/offline/unsupported states remain truthful. No ranking, trial/login, original SoundSeeker/index or actual source changes.

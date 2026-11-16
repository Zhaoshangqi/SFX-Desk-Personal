# Result waveform / four-region refinement

User approved preserving left navigator, middle results, right details and bottom multichannel editor. No ranking/model/schema changes, original SoundSeeker changes, real profile scans or installations. Source reads and QA writes use isolated E-drive fixtures. Candidate1342 published after scoped acceptance;1255 retained.

## Implementation

- Result rows now prioritize actual waveform, filename, localized category, duration, semantic similarity, sample rate and channels. Only semanticScore is shown as CLAP similarity, never keyword score or a probability. Description/path remain in tooltips and details; original CatID remains available.
- Visible-row IntersectionObserver subscriptions feed a shared API-owned serial queue. Scroll-away cancels pending work; columns deduplicate; stale ownership cannot publish into replacement rows. One short initial scroll delay, no artificial delay between queued reads. 512-entry bounded memory cache; ready entries expire after30s, errors after5s on re-subscription/new record. This is not a continuous disk watcher.
- New waveform_thumbnail RPC returns max-pooled1–96 real peaks in a separate cancellable thumbnail worker lane/scope. Existing validated waveform/preview disk metadata is reused. Cold sources are decoded with bounded SoundFile blocks, not FFmpeg/proxy conversion; no model invocation or player preview lock. Unsupported/offline sources show a local dash and explanatory tooltip, not fabricated waves.
- Small waveforms inherit row selection/drag intent; they are not another crop/seek control. Existing bottom multichannel editor stays unchanged. Quick detail actions move above metadata, duplicate directory/format fields consolidate, full path is default-collapsed. Navigator/filter/results/details share the language selection without re-searching.

## Corrections caught during verification

- Independent review caught the native worker handshake still expecting five lanes after Python added a sixth. Native contract and capability fixtures must accept the matching six-lane worker while rejecting incompatible workers.
- Expired entries retained by another visible column bypassed cache expiry. New subscribers now revalidate expired live entries and update all listeners; same-key newly fetched records resubscribe. Tests cover both ready/error recovery.
- Real Windows concurrency test reproduced PermissionError while two decoders atomically published the same cache target. A denied replacement now succeeds only when a fully validated same-identity winning cache already exists; missing/invalid targets still raise, staging always cleans up. This does not acquire the player lock or overwrite audio.

## Automated evidence

- Structural feature red and regression logs retained under `.cache/result-waveforms-*` (integration, TTL, queue speed, Windows replacement). The exact failing assertions were rerun after production fixes.
- Final frontend: typecheck pass;56 suites /1095 tests pass, `.cache/result-waveforms-typecheck-final.log` and `.cache/result-waveforms-frontend-final.log`. Default high-parallelism first run had one existing reference preparation timeout; isolated6/6 passed. A bounded-worker rerun overlapped an intentionally red added queue test and correctly failed; final stable bounded run passed in62.44s. No timeout assertions weakened.
- Parent Python focused regression:245 passed in77.51s, `.cache/result-waveforms-python-final-2.log`; includes thumbnail cache/identity/cancellation and scheduling isolation. First run had242pass/1fail and exposed the Windows cache race; failure log retained.
- Additional implementation-agent regression:288 Python tests,29 Rust scheduling tests and1 capacity test passed before independent review. These do not substitute for final native handshake/package acceptance.

## Native package gate

- Full worker/frontend/Rust build passed, `.cache/result-waveforms-build-1342.log`. Native app SHA256 `ce835b40ee6ed31f68637b0a81185f546659372d4646e564ccd359fe111921ff`; worker SHA256 `ed6af385f95f12e5c499fa35310e333ef7ba808dcd6240f6c67e334db67c9544`. This is not SkipWorker. Sidecar binds the existing default E-drive profile, but test launches explicitly use the isolated profile and verify live health identity before operations.
- Frozen-worker QA: `.cache/library-progress-packaged-20260910T054342Z-de6b49c4a615/report.json` passed: three fresh tagged/synthetic sources, real scanning/vector/UCS work, incremental reuse, clean restart and source hashes unchanged. Initial harness invocation pointed at the candidate parent instead of its app directory and failed preflight before launching; corrected explicit app path passed.
- Native UI: `.cache/library-progress-packaged-20260910T054342Z-de6b49c4a615/data/library-progress-ui-f2498f817fe74c01925418af0763252e/report.json` passed, including uiChecksPassed/sourceUnchanged, no error, exit0 and no remaining owned PIDs. The helper launched only its hidden/muted/job-owned QA app;14 safety/assertion self-tests passed.
- Three genuine frontend-scheduled thumbnail RPCs were observed, each on the owned thumbnail scope, for visible rows. All three returned96 peaks; native SVG path coordinates were compared against each actual response, not a generated stand-in. First uncached one-second fixture RPCs took40.7/128.9/43.2ms including IPC, not a large-file benchmark. Test tones are steady amplitude, so their true peak envelopes appear rectangular in screenshots.
- At1440x900 and1280x900, all four regions stayed inside the viewport, seven headers/cells aligned and no page overflow occurred. Results widths978/818px, filename columns447/329px, waveform100px. Screenshots08-1280 and09 visually inspected: mint-on-black, Chinese categories, detail actions before metadata and exact expanded file path. Larger overflowing tables can scroll internally.
- Native thumbnail click produced real player preparation/play, then Space pause/play and Arrow/Home/End focus/selection passed. The existing scan-progress/native history/facet-refresh tests also passed without losing draft, checks, selected/player identity. Actual REAPER drop acceptance was not rerun.
- Parent focused native worker regression:84/84 passed, `.cache/result-waveforms-rust-worker-final.log`; reviewer also reported84/84 and rustfmt pass. New tests use the current Python hello and reject five/missing/duplicate/unknown/extra/malformed lanes, without relaxing version/capacity/owner checks.
- Full Rust run:134 passed /1 failed (`.cache/result-waveforms-rust-final.log`). Unchanged `desktop/src-tauri/src/commands.rs:362` inserts version8 as a future version, but unchanged `db/mod.rs:7` already sets SCHEMA_HEAD=8, causing a UNIQUE schema_migrations constraint failure in that test fixture. Deferred as unrelated; no database code or fixture was modified to conceal it. No claim that the entire Rust suite passed.
- `Start-SFX-Desk.cmd` now selects1342; old1255 remains. No user application was forcibly closed or automatically opened during publication.

## Limits

No real-library large-corpus throughput, cold multi-hour/UNC audio, native-device listening, sustained playback FPS or REAPER drop acceptance claim in this turn. Real source audio and default profile are not test fixtures. Cold long/compressed sources still require decoding; unsupported thumbnail codecs do not trigger heavy conversion just to decorate the list. Ranking and scan behavior are unchanged.

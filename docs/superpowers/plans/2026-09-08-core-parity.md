# Core Local Workflow Parity Implementation Plan

**Goal:** Implement the approved local SoundSeeker-style workflow, prioritizing search responsiveness and the explicitly requested waveform selection-to-DAW path. Full parity remains an itemized acceptance scope, not an unverified same-day claim.

**Architecture:** Keep source audio read-only. The bottom player owns a time selection, zoom, transport and region loop. Commit selection changes before background preparation of a durable, original-rate/channel float WAV; only a ready artifact can enter native OLE drag. Store owned clips under `data/exports/clips/<UUID>` so DAWs referencing them are not broken on exit. Tauri resolves only validated owned artifact tokens. Profile search on an isolated personal catalog and preserve stable full-result semantics while reducing repeated work.

**Approved basis:** `docs/superpowers/specs/2026-09-02-sfx-desk-personal-design.md`, player/independent delivery sections, and the user's explicit 2026-09-08 request. No account/license/cloud implementation; no original executable/index modifications, C-drive installs or user DAW-project edits.

## 1. Clip artifact backend — completed
- [x] Tests first: sample-accurate bounds, original rate/channels, non-destructive source, invalid/stale selection, collision-safe durable output and manifest. 69 clip tests passed.
- [x] Implement isolated `audio_clips.py` and wire the worker method after review. Source identity in preview/clip preparation prevents exporting a different modified file than previewed. Bounded audition proxy is generated from the cropped artifact, never used as DAW output.

## 2. Player and native transfer — completed
- [x] Component tests first: click seek, drag-create/resize selection, numeric bounds, zoom/reset, selected-region play/loop/stop, readiness and stale response rejection. 21 frontend tests passed; build passed.
- [x] Add a dedicated waveform player instead of growing App; keep native audio playback and existing selection workflows compatible.
- [x] Add Rust owned-artifact token resolver and native transfer command; reject traversal/missing/unpublished artifacts. Do not delete clips on exit. 33 Rust tests passed, 2 helper fixtures ignored; Clippy passed. Independent review's three P2 issues fixed and rechecked.

## 3. Search profiling and optimization — completed
- [x] Record cold and warm timings on an isolated copied personal catalog; use profile evidence, not language assumptions. See `reports/search-profile-2026-09-08.json`; not a p95 or universal semantic speedup claim.
- [x] Add targeted regression tests and make bounded query optimizations without dropping matches or changing snapshot/refinement semantics. 36 tests passed, 11 full ordered membership/score hashes unchanged.

## 4. Packaging and acceptance — completed for available scope; native acceptance deferred
- [x] Review independent changes, run targeted tests and build serially before launching the package. Final frontend 22, Rust 34 passed (3 ignored); Clippy/build passed. Python 90 targeted tests passed plus overlapping 36 search regressions.
- [x] Exercise actual packaged waveform and 451-row search UI; validate exact cropped frames/channels/duration and retained file paths. See `docs/verification/2026-09-08-core-workflows.md` and final-hash reports. Fixed a packaged Shell verbatim-path failure and structured error display discovered during acceptance.
- [ ] **Deferred, not passed:** native clipboard and DAW file-drop/reopen acceptance. REAPER Computer Use denied application control; Win32 clipboard access denied (error 5) even with escalated execution. No alternate input tool bypass. Re-run full `verify_waveform_ui.py` (without `--core-only`) plus isolated DAW receiver validation after required access exists.
- [x] Maintain a local-feature parity checklist with evidence and remaining items, update portable guides and report exact tested scope. Full feature parity remains explicitly incomplete; this milestone does not close the larger spec.

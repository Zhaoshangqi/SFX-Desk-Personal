# Playback, layout and search fidelity implementation plan

> For agentic workers: use subagent-driven-development with disjoint ownership; no Git or new branches. This is a scoped continuation of the user-approved independent desktop and screenshot-based SoundSeeker workflow, not a fresh product design.

## User-approved contract

- Single ordinary result-row click selects and auditions that file; Ctrl/Shift checkbox/range selection and drag gestures must not spuriously play. Repeat selection can retrigger playback. Space toggles the current main/region playback, ignoring editable fields, IME, modifier/repeat keys and other explicit controls. Never play two audition sources simultaneously.
- Show actual separate source-channel waveform data (mono/stereo/multichannel), labelled independently, no duplicated mono illusion. Retain sample-accurate non-destructive selections and source-freshness checks. Replace browser audio transport/progress with compact explicit transport, time and volume; waveform is the sole seek surface.
- Native DAW transfer remains the existing validated implementation. Ordinary dragging from a prepared selected region or dedicated transfer area sends it without Ctrl; empty waveform drag still creates a range and handles edit boundaries. Make gestures explicit and preserve cancellation/no-stale-transfer protections.
- Top search submission is a fresh all-library root search, resetting sidebar scope, old within-results scope and relevance-obscuring sort. Sidebar selection is explicit browsing/filtering; it must not silently constrain the next top search. Saved/refinement actions retain their explicit scope.
- Match screenshot hierarchy: top full-width search, left navigation/categories, central results, right details, bottom full-width multi-channel waveform and one compact transport row. Keep existing cold-black/mint preference and real controls; do not invent cover art. Preserve resizers, details toggle, library management, compact history and working DAW delivery.
- Investigate AI result mismatch using verified source/owned copies, query/translation/filter/sort/model/vector identities. Ask for one user mismatch example asynchronously. Fix demonstrable differences only; no unverified claim that native original rankings or quality exactly match. Original process/index and source audio remain read-only, no login/license changes.

## Steps

| Step | Status | Output |
|---|---|---|
| Inspect current behavior and evidence | completed |1045 baseline; waveform mono peaks/native controls/Ctrl region transfer; top search keeps filters/scope; original precise native algorithm not established by JS bridge|
| Implement player and workbench interactions | completed |Media/workbench handed off; row-focus Space, hidden modal guard, region seek state and corrupt proxy repairs covered by red/green tests|
| Verify search parity hypotheses and regressions | completed |Parent full frontend924 and focused backend277 pass; independent reviews closed; neutral-control screenshot still matches original Top11, exact native ranking explicitly deferred pending its observed preprocessing/fusion contract|
| Build and deliver isolated candidate | completed |1235 App+Worker built; launcher selects new package with same personal-data/default;1045 hashes preserved;924 frontend/277 focused backend and both frozen-worker acceptance commands pass; native GUI/DAW acceptance and exact original AI ordering remain explicitly deferred|

## Ownership

- Media worker: WaveformPlayer.tsx/types/tests/waveform.css, Python media preview producer/cache and media tests. Do not edit App.tsx/contracts.ts/workbench.css. Add optional autoPlaySignal prop to player; its change/new mount with positive signal plays ready selected source. Player owns Space + transport + ordinary region transfer; notify parent/frontend of final prop shape. Preview keeps legacy peaks and adds channels:number/sampleRate:number/channelPeaks:number[][] from source per-channel data.
- Workbench worker: App.tsx/result rows/ResultPane/layout/navigation styles and tests; no WaveformPlayer/backend edits. Coordinate optional autoPlaySignal with media worker. Use screenshot at C:/Windows/TEMP/codex-clipboard-e0498668-35d8-4bd5-836a-b2223ffa8388.png as reference, no original-app or GUI control. Report DOM/layout evidence only.
- Parent: search backend/effective ancestor query tests, original-source inspection and exactness evidence, integration/build/launcher/docs. No live profile writes except backward-compatible app startup through explicitly configured candidate; all QA uses owned .cache copies. No fresh installations or C-drive output.

Full57 remains open. Unrelated deferred KB benchmark proofs are not the active task. No native GUI/browser/DAW/OLE/clipboard manipulation or original app execution; supplied screenshot is the visual reference. User-facing native visual fidelity cannot be declared passed from DOM tests alone.

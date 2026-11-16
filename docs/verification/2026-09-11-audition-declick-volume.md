# Audition stop declick and persistent volume

## Root causes

- The bounded audition was copied from arbitrary PCM frame boundaries. A nonzero final sample followed by silence causes an instantaneous discontinuity, even with perfectly continuous disk playback.
- Manual pause previously called the media element's `pause()` immediately. Rewinding for Stop happened before any output envelope.
- `App` keys `WaveformPlayer` by material/source identity; its previous component-local `useState(1)` therefore reset the slider and both media elements on a new material.

## Changes

- Only audition audio receives short, duration-adapted edge fades. The source, original-channel/rate durable clip, DAW transfer token and original sample values are not modified. The region audition cache policy is versioned so an earlier hard-cut cache cannot be reused as a new preview.
- The interactive player's Web Audio gain applies a 5 ms ramp before a manual pause. The media pause follows after a 12 ms settling interval; Stop rewinds only after that callback. Pending callback cancellation and playback ownership checks prevent a late Stop from rewinding a subsequent playback.
- Playback starts without an added timer; gain rises when media playback actually starts. Gain envelopes do not change the user's media volume or slider.
- `App` owns preview volume independently of keyed players. The validated setting persists in `sfx-desk-preview-volume`; zero is preserved, invalid saved values default to one, and blocked storage does not break the in-memory setting.
- Audio requests use anonymous CORS for the Web Audio route. The installed Tauri 2.11.5 asset protocol was checked locally and sets the response origin header. Native nonzero-signal verification remains necessary; a media `playing` event alone would not detect a CORS-silenced graph.

## Verification

- Red reproduction: keyed player switches reset both 0.37 and 0 to 1. The regression tests now cover controlled-player remount, App's two-phase preview loading, initial playback volume, storage restoration and storage failure.
- A rapid Space restart regression initially left gain at zero because already-playing media need not emit another `playing` event. The accepted current play promise also restores the gain now, with epoch checks before doing so.
- Review probes exposed active retrigger and external-handoff hard cuts. Retrigger now fades out before rewinding; a non-seeking resume holds the interpolated gain; external Stop uses the same envelope. Additional red tests reproduced queued old pause events and natural end during the retrigger delay. Current media state now rejects stale pause/end events, and the guarded restart reinstates its own intent before `play()`.
- Initial targeted frontend regression: 224 tests passed, TypeScript passed. Initial full frontend run: 1,337 passed, one failure from a two-phase preview test mock returning full-file data for the new region RPC. That fixture now returns the actual region contract; its 19 tests, including two App volume tests, pass. Final integrated results are recorded below once available.
- Integrated Python verification: **229 passed** (`.cache/declick-integrated-python.log`), including both audition routes, original exports, source identities and scheduling. The constant-amplitude fixture retains exactly 126,000 frames, zero endpoint samples, unchanged interior samples and zero original-export sample error; full numerical detail is in `docs/verification/2026-09-11-region-declick-backend.md`.
- Native-verifier safety self-tests: **46 passed** (`.cache/declick-ui-selftest.log`). The verifier uses an analyser before an enforced zero-gain output to test actual nonzero decoded Web Audio without emitting sound. It retains an additional process-wide `--mute-audio` safeguard.
- Final shipping-source frontend suite: **72 files, 1,346 tests passed** (`.cache/declick-full-frontend-shipping.log`). TypeScript passed. The final seven focused player/reference files passed 171 tests before this full run. A follow-up independent read-only review reproduced and then confirmed the media-event race fixes; no new blocking P1/P2 was found in that scope.

## Candidate

`portable-candidates/audition-declick-20260911-v2/SFX Desk Personal` was built after the final media-event fixes. The worker was fully rebuilt for the backend changes and its hash checked before reuse in the frontend-only v2 build. TypeScript, Vite and Rust release compilation passed. The earlier v1 candidate is retained but is not the accepted launch target.

- App SHA-256: `93aa8a0789c04ed544fbb851914154aa215967561542a857156bc1b650d4003b`.
- Worker SHA-256: `27382f3c73b1318036a3259cefcf9ba21c035c45cf1effade73daf2d73ff51c2`.
- `data-location.json` binds the existing `personal-data/default`. The native verifier overrides it with its isolated synthetic profile and verifies the effective health identity. Production was not launched or rescanned during this work.

## Accepted native package

The v2 candidate passed the complete native `--player-controls` run, including subsequent indexing progress, category refresh, workbench navigation and three-viewport layout checks. Report: `.cache/startup-workspace-qa-20260911-9973a117cf/library-progress-ui-556f854add514508a89ba92bfa97a0f3/report.json`.

- Eight signal probes cover two files, full and selected media, at volume 0.37 and 0. At 0.37 all four decoded pre-mute peaks are approximately 0.02615, proving the actual CORS-enabled audio route is not silently broken. At zero, all four peaks are zero. All downstream output peaks remain zero under the verifier's enforced mute.
- Every probe observes the actual paused state and zero envelope gain after the 5 ms ramp. Eight selected-row stop checks also pass. Two reloads restore the exact slider/storage values 0.37 and 0 respectively; the verifier then restores the profile's original raw volume setting.
- Ordinary region preparation remains independent of durable DAW clipping. The loaded synthetic fixture observes Space-to-`playing` at 26.3 ms and region RPC duration at 27.2 ms; the RPC starts before the keypress, so these intervals have different start points. These are one-second synthetic-fixture observations, not physical output-device latency or large-library guarantees.
- Selected restart/end, looping, Stop rewind, zoom/reset, outside-click clearing, button focus behavior, and genuine durable-token readiness pass. No native clipboard or external DAW drop was performed.
- Effective profile/model identity, source hashes, and process cleanup pass with no remaining owned processes. The existing deliberately malformed iXML fixture's expected metadata warning is retained.
- The volume/signal screenshot was visually inspected. `Start-SFX-Desk.cmd` now points to v2; previous packages remain available. No running production instance was closed or opened.

## Boundaries

All authored files, test outputs, development caches and packages remain on E:. Runtime QA uses only the prevalidated isolated synthetic profile, not the user's production library or the original SoundSeeker installation. Automated PCM/signal and UI evidence is not physical audio-device loopback or human listening acceptance. Very short audition regions necessarily have duration-adapted fades; original exports remain sample-preserving.

## Native verifier corrections

Two initial v2 native runs stopped on new verifier sequencing mistakes, without changing the candidate:

- `library-progress-ui-68dd79696ba544a5bbf153f5f6061de6` passed the basic transport and the first file's full/region signal checks, but armed its second-file sampler when `paused` was false before the queued `play` event finished. The verifier's own document-level play listener then muted it. It now requires an observed `playing` event before unmuting a verified zero-output route. The corresponding verifier regression failed before this correction and passes after it; mute/CORS/nonzero-PCM checks remain strict.
- `library-progress-ui-01a1a7e3da874228b586be9524453b9f` passed all four 0.37-volume full/region signal checks across both files. On reload it clicked a startup row while its explicit All Resources search was still in flight; that completion legitimately replaced the old selection, cancelling preview. Recorded timings were selection detail at 241 ms, search completion at 253 ms, preview cancellation at 256 ms. The verifier now waits for its new search response and the result table's `aria-busy=false` before choosing a material. It does not lengthen a timeout or change product search behavior.

Both reports show unchanged source hashes, restored synthetic-profile volume storage, and no remaining owned processes after cleanup. Reports are under `.cache/startup-workspace-qa-20260911-9973a117cf/`; the final verifier still passes 46 safety self-tests.

## API references

The audio-clock gain approach was checked against [MDN AudioParam linearRampToValueAtTime](https://developer.mozilla.org/en-US/docs/Web/API/AudioParam/linearRampToValueAtTime) and [MDN createMediaElementSource](https://developer.mozilla.org/en-US/docs/Web/API/AudioContext/createMediaElementSource). The project's installed Tauri asset handler was used as the definitive CORS implementation evidence.

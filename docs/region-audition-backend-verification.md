# Bounded region audition backend — verification and handoff

Date: 2026-09-11. Backend-only changes in the E: development workspace; no repository, packaging, launcher, frontend, native UI harness, production personal-data, or original D: installation/index changes in this work.

## Root cause and contract

The existing selection playback path calls `DesktopService.prepare_clip`: `AudioClips.prepare` validates and reads the original, creates a durable original-quality float WAV and manifest, then FFmpeg converts that clip into a stereo 48 kHz preview. It also runs on the single `media` lane. Using that route for every audition couples playback preparation to original-source work, export creation, conversion, and unrelated queued media work.

The new call is the existing `preview` method with `phase="region"`, positive integer `file_id`, finite seconds `start`/`end`, and the loaded complete preview's lowercase 64-hex `source_identity`. It returns exactly:

```json
{"previewPath":"<owned local cached WAV>","duration":2.625,"sourceIdentity":"<loaded identity>","fileId":1,"startFrame":6000,"endFrame":132000,"sampleRate":48000,"channels":2}
```

Frontend integration: `api.scheduledRequest('preview', {phase:'region', file_id, start, end, source_identity}, 'preview', 'waveform-selection')`. No new scheduling scope. Preparation of a durable clip remains a separate `prepare_clip` request; this backend adds no 300 ms delay.

`DesktopService.preview` routes region requests before the whole-preview lock, source identity re-resolution, waveform extraction, or whole-file playback preparation. Non-region calls with non-null bounds fail rather than silently ignoring a selection. `AudioClips.prepare`, `prepare_clip`, and `export` are unchanged.

## Snapshot and resource boundaries

- Audition means the explicitly loaded preview snapshot, not the current original. The original may subsequently change or disappear: a valid loaded snapshot remains auditionable; durable clip preparation still requires the original and matching identity.
- `waveform_preview.read_complete_preview` is mandatory on every cold/hit request and before publication/return. It validates complete-v3 metadata including file ID, identity, exact expected proxy path, byte count, and nanosecond mtime. Region copying also validates the actual opened handle's revision and WAV/WAVEX PCM16, 48 kHz, stereo, nonempty frames, and duration versus the snapshot within the existing one-frame tolerance.
- Only the owned local `cache/previews/<identity>.v3.wav` is opened for audio. No `file_path`, original `source_identity()` lookup, decoder invocation, staging, network original, or export allocation in this path. Linked cache entries/ancestors and network cache roots are rejected.
- Seconds round to nearest 48 kHz sample frame, ties to even, end exclusive. No clamping. Negative, nonfinite, boolean, empty, reversed, beyond-proxy, and oversized ranges fail closed.
- Reuses the existing 30-minute selection and conservative 2 GiB output guard. PCM copies read at most 65,536 stereo int16 frames per block (262,144 bytes of sample data), independent of proxy length. A maximum-duration result contains 345,600,000 PCM bytes plus the 44-byte WAV header. This is a per-request bound, not a total cache quota.
- Cache names are deterministic: `region-v1-<identity>-<startFrame>-<endFrame>.wav` plus `.json`. Hits validate the result/bounds/duration, WAV format, frame count, exact output size, output mtime, and source-proxy revision. Invalid/orphan/stale entries are rejected and removed, not returned or regenerated through a whole-file fallback in the same request. A later request can recreate a removed region only from a currently valid complete proxy.
- UUID-private partial files, checkpoints before/after bounded reads and before publication, and the existing request `commit()` boundary prevent cancelled work from publishing. Both partial files are cleaned; publication failure removes the owned pair. Cancellation on a valid cache hit preserves that existing entry. Cancellation after commit follows the existing committed-result semantics.
- Complete preview files and durable exports are not pruned. No dependencies added. Malicious concurrent filesystem replacement and same-size/same-mtime tampering are outside the existing cache revision trust model; no cryptographic content hash is claimed.

## Scheduling and compatibility

`LANES` is now exactly `query, media, maintenance, status, control, thumbnail, audition`. Only `method == "preview"` with `params.phase == "region"` routes to `audition`. `prepare_clip`, exports, whole/waveform previews, and external-reference previews remain on `media`, even if another method supplies `phase="region"`.

Existing owner cancellation isolates `preview/waveform-selection` from whole-preview owners. The dedicated executor does not bypass global 64-in-flight/byte limits, per-lane 32-pending limits, writer backpressure, or existing owner-domain caps. A full media pending queue alone does not prevent region execution when global capacity remains.

Rust handshake validation requires all seven unique lane names and rejects missing, duplicated, unknown, extra, malformed, and old six-lane capabilities. Multiplex/scheduling/owner versions and capacities are unchanged. Python and Rust must be delivered together; the matching package build is the parent's responsibility.

## TDD and verification evidence

Actual red first, before region implementation: `pytest tests/test_region_preview.py tests/test_region_scheduler.py -q --tb=line` produced **64 failures**. The API rejected `start`, the region module/lane was absent, and the barrier tests demonstrated audition could not run while media was blocked. After implementation those same 64 tests passed.

Rust red first: the new `handshake_accepts_exact_seven_lanes_in_any_order` test failed with the compatibility error against the old six-lane validator. After adding the seventh required lane and aligning fixtures, **85 Rust worker tests passed**, including the real current Python hello, real spawned worker multiplex/cancellation tests, six-lane rejection, and strict lane-shape checks.

The final broader Python regression run passed **440 tests in 195.15 s** across region, original clip semantics, waveform, preview identity/staging/cancellation, and scheduler owner/queue/review tests. The final focused region run passed **83 tests**, with the opt-in timing test skipped in that run (it passed separately with timing enabled). Additional checks cover orphan-cache cleanup and an actual region copy completing with one running and 32 pending synthetic media jobs. A review found that Python equality would accept boolean/float file IDs in complete-proxy metadata: both added tests first failed with `DID NOT RAISE`, then passed after adding a strict integer check inside the region snapshot validator. Rust formatting checks passed for all three touched Rust files.

All commands run from `E:\zhaoshangqi\AI\soundseeker-model-kit`. Dot-sourcing `scripts/dev-env.ps1` sets TEMP/TMP, Python bytecode, Cargo target/home, and tool caches to E:. Tests use `.venv` Python and private synthetic pytest directories. No full application/package build is needed:

```powershell
. ./scripts/dev-env.ps1
./.venv/Scripts/python.exe -m pytest tests/test_region_preview.py tests/test_region_scheduler.py -q
./.venv/Scripts/python.exe -m pytest tests/test_region_preview.py tests/test_region_scheduler.py tests/test_audio_clips.py tests/test_preview_identity.py tests/test_waveform_preview.py tests/test_preview_staging.py tests/test_preview_cancellation.py tests/test_request_scheduler_owners.py tests/test_worker_scheduling.py tests/test_worker_scheduler_review.py -q
cargo test --offline --manifest-path desktop/src-tauri/Cargo.toml --lib worker:: -- --test-threads=2
$env:SFX_REGION_TIMINGS="1"
./.venv/Scripts/python.exe -m pytest tests/test_region_preview_timings.py -q -s
Remove-Item Env:SFX_REGION_TIMINGS
```

## Controlled timings — not audible latency

Opt-in reproducible test: `tests/test_region_preview_timings.py`. Seven sequential comparisons using a synthetic 12-second, 96 kHz, four-channel FLOAT source; loaded complete proxy prepared before timing; selection 3.125–5.75 seconds, 126,000 stereo proxy frames (504,000 PCM bytes). The old route runs real `DesktopService.prepare_clip`, including original-quality durable export and real FFmpeg. Each new cache-miss trial removes only its prior region pair; each hit follows its miss. Region calls forbid original lookup and FFmpeg resolution and assert no new export files. The synthetic source hash is unchanged.

| Backend path | Median ms | Min–max ms |
| --- | ---: | ---: |
| Old `prepare_clip` | 446.1305 | 381.8002–1214.0785 |
| New region, application-cache miss | 15.6538 | 7.1335–292.7994 |
| New region, cache hit | 3.8882 | 3.5942–5.3567 |

Raw ms samples in trial order:

- Old: `513.8518, 446.1305, 413.5816, 494.3052, 381.8002, 1214.0785, 409.2212`
- Miss: `10.9038, 19.0245, 292.7994, 7.5121, 15.6538, 21.9232, 7.1335`
- Hit: `4.6599, 3.8882, 5.3567, 3.5942, 4.2313, 3.7668, 3.6487`

The regression suite was also active during these trials; timings include host scheduling/storage noise, and the 292.8 ms miss outlier is retained. “Cache miss” is not an OS-cold disk benchmark. These are direct backend wall times only: no frontend 300 ms delay, WebView transport, native playback preparation, output device latency, network source, or listening was measured. This is not an instant-playback guarantee.

## Changed files and remaining parent work

- `src/sfx_model_kit/region_preview.py`: proxy-only bounded copy, cache receipt validation, fail-closed cleanup, cancellation/commit.
- `src/sfx_model_kit/desktop_service.py`: only `preview` signature and phase routing.
- `src/sfx_model_kit/request_scheduler.py`: seventh lane and exact region routing.
- `desktop/src-tauri/src/worker/transport.rs`, `transport/tests.rs`, `multiplex_tests.rs`: strict seven-lane handshake and corresponding fixtures/tests. The separate Python multiplex fixture script is unchanged.
- `tests/test_region_preview.py`, `tests/test_region_scheduler.py`, `tests/test_region_preview_timings.py`: synthetic regression/queue/timing coverage.
- `tests/test_request_scheduler_owners.py`, `tests/test_worker_scheduling.py`: expected seven-lane capability payloads only.
- This focused verification document.

Frontend waveform behavior, native UI/listening QA, browser asset permissions, packaging/release checks, and any launcher changes remain with the parent. Startup/catalog work and `DesktopService.__init__`/`search` are not modified here.

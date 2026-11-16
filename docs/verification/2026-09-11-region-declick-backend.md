# Region audition endpoint de-click: backend verification

Date: 2026-09-11. Workspace: `E:\zhaoshangqi\AI\soundseeker-model-kit`.

## Scope and implementation

Only these maintained files are changed by this task:

- `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\region_preview.py`
- `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_region_preview.py`
- `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_service.py` (follow-up: only `prepare_clip` audition-preview conversion)
- `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_selection_preview.py` (follow-up: new fallback-preview regressions)
- `E:\zhaoshangqi\AI\soundseeker-model-kit\docs\verification\2026-09-11-region-declick-backend.md`

The previous audition path copied a selected PCM16 proxy slice bit-for-bit, including nonzero first/last frames. Starting/stopping that output against silence therefore introduced an abrupt sample discontinuity.

The change applies a linear, symmetric gain envelope only to the selected audition edges. For a region containing `N` frames, the edge length is `F = min(240, ceil(N / 2))`. At selection-relative frame `i`, edge gain is `min(i, N - 1 - i) / max(1, F - 1)` when the distance to an endpoint is less than `F`; other frames are not assigned or converted. Both channels receive the same gain, with nearest-integer PCM16 rounding. There is no normalization, channel mixing, dithering, padding, trimming, or source write.

- At 48 kHz, each nominal edge window contains 240 frames (5 ms); the zero-to-unity interval spans 239 sample periods (4.979 ms).
- Short selections shrink both windows symmetrically. A one- or two-frame audition becomes silence without dropping frames. Three frames retain the middle sample. Odd-length windows meet at unity and are not multiplied twice.
- Offsets are relative to the entire selection, not each read block; a fade-out crossing a 65,536-frame read boundary remains continuous. Reads retain the existing bounded block size.
- Cache basename changes from `region-v1-<identity>-<start>-<end>.wav` to `region-v2-<identity>-<start>-<end>.wav`; receipt version is also 2. Valid legacy v1 artifacts are not reused or modified. A v1 receipt at a v2 destination is rejected and removed under the existing invalid-cache policy.
- Loaded-proxy identity/receipt/header validation, local owned-cache checks, source revision checks, cancellation checkpoints, commit behavior, temporary-file cleanup, and atomic replace publication remain in place.

No changes to complete-preview generation, original-source decoding, durable AudioClips exports, frontend, harness, or persistent volume. The authorized fallback follow-up changes only audition-preview FFmpeg muxer metadata flags and bounded temporary-file edge edits, detailed below. No builds, native app runs, production-index operations, installations, or Git operations were performed. The AGENTS check was limited to exact workspace ancestry and the owned source/test/document directories; it did not traverse `.cache`, `models`, or `node_modules`. No additional on-disk AGENTS.md was found at those locations.

## Initial region TDD sequence and test results

1. Before changing tests or production code: existing region suite **75 passed in 4.20 s**.
2. Tests changed first, production code still unchanged: **28 failed, 73 passed in 6.89 s**. The endpoint regression failed on all four nonzero boundary channel samples. Duration/shape, expected fade, old-cache reuse, receipt version, and the updated v2 link-guard expectation also exposed the missing implementation. Silence and unrelated guards already passed.
3. After the production change: region suite **101 passed in 5.84 s**.
4. Combined regression: **182 passed in 16.82 s**, no skips or failures:
   - `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_region_preview.py`: 101.
   - `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_audio_clips.py`: 69, file unchanged.
   - `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_region_scheduler.py`: 12, file unchanged by this task.

Key region regressions:

- `test_region_fades_nonzero_hard_cut_endpoints_to_zero`: known nonzero endpoints, exact shape, zero endpoints, untouched interior, and byte-unchanged loaded proxy plus its metadata.
- `test_region_preserves_stereo_pcm_interior_without_source_or_preview_lock`: exact reference envelope across a 126,000-frame region, bounded reads, no preview lock/original fallback.
- `test_region_fade_is_symmetric_duration_adapted_and_block_independent`: 19 lengths: 1, 2, 3, 4, 5, 239, 240, 241, 478, 479, 480, 481, 1001, 65535, 65536, 65537, 65655, 65775, 131073. Checks symmetry, monotonic ramps, exact frame boundaries/duration, reference samples, and unchanged interior.
- `test_region_fade_preserves_channel_isolation_silence_and_pcm16_range`: silent channel, negative full scale, positive full scale, complete silence, and +/-1 PCM16 levels; no gain above unity or channel leakage.
- `test_region_v2_does_not_reuse_or_modify_legacy_hard_cut_cache`: seeds a fully valid v1 WAV/receipt, requires a new faded v2 artifact, and verifies legacy bytes remain unchanged.
- Existing invalid source/cache, cancellation, short-read, snapshot-change, publication-failure, stale-hit, path-link/network, and rounded-end tests remain passing. The quarter-frame-short proxy test now expects faded audition edges while retaining its exact end-frame semantics.

The region fixture forbids original-source resolution, fallback preview, AudioClips preparation, FFmpeg resolution/execution, and subprocess spawning during its audition calls. The unchanged export suite separately exercises synthetic original-source/FFmpeg paths to verify their existing fidelity; this is not use of a production source or an added region decode path.

Export sample-fidelity checks include `test_clip_preserves_original_samples_and_publishes_durable_manifest` at 96 kHz/6-channel FLOAT, 44.1 kHz/mono PCM24, and 192 kHz/stereo FLOAT; `test_ffmpeg_fallback_preserves_original_surround_samples`; `test_real_unsupported_alac_format_uses_lossless_original_decode`; and fractional-frame/end-exclusive tests. These use exact sample-array equality, not audio duration alone.

## Quantitative PCM16 evidence

Read directly from the retained red/green WAV artifacts, not estimated from the implementation. Main fixture: stereo, 48 kHz, selection frames `[6000, 132000)`, 2.625 seconds.

| Measurement | Before, hard cut | After, audition fade |
| --- | --- | --- |
| Frames | 126,000 | 126,000 |
| WAV bytes | 504,044 | 504,044 |
| First frame, L/R | -26,768 / 26,767 | 0 / 0 |
| Last frame, L/R | -31,841 / 31,840 | 0 / 0 |
| Absolute channel peaks, L/R | 32,768 / 32,768 | 32,768 / 32,768 |
| Interior `[240:-240]` | 125,520 frames | Exact match, max error 0 |

Exactly 478 frames / 956 channel samples change in this fixture: 239 attenuated frames on each edge; the two additional unity-gain edge frames remain equal. First four output frames: `[0,0], [-112,112], [-224,224], [-336,336]`. Last four: `[-400,400], [-266,266], [-133,133], [0,0]`.

The red and green loaded-proxy files have identical SHA-256: `95a8d6f92729fcef7f1585f6f08220f1dd15f0262ed16e3e39ab91040a26f3da`. The endpoint regression additionally compares the proxy and receipt bytes before/after the same audition call.

A separate 1,001-frame constant stereo fixture `[23900, -11950]` measures maximum adjacent sample step with a zero frame prepended and appended:

- Hard cut: `[23900, 11950]` PCM16 units.
- Faded: `[100, 50]` PCM16 units.
- Both endpoint-to-silence jumps become zero; the maximum remaining ramp step is 239 times smaller, or **47.568 dB lower in sample-step magnitude**. This is a synthetic sample-discontinuity metric, not a perceptual click-loudness measurement.

## Exact evidence locations

All runtime fixtures, caches, bytecode, temporary files, and evidence logs for this task stay on E:. Tests source `scripts/dev-env.ps1` and use the project virtualenv; each pytest invocation receives a unique `.cache` basetemp and separate pytest cache.

Baseline basetemp:

`E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\region-declick-baseline-db23734124a0487993ed08f13f6078c3`

Red basetemp / log:

- `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\region-declick-red-e5af8fcb3a184de8b8e5e4a4d7b239a1`
- `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\region-declick-red-e5af8fcb3a184de8b8e5e4a4d7b239a1.log`

Green basetemp / log:

- `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\region-declick-green-92f4f8798f7440a1949cc12190edc8d9`
- `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\region-declick-green-92f4f8798f7440a1949cc12190edc8d9.log`

Combined regression basetemp, log, and per-test JUnit results:

- `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\region-declick-regression-98f21154360d46ca9b6e1725f3903fd3`
- `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\region-declick-regression-98f21154360d46ca9b6e1725f3903fd3.log`
- `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\region-declick-regression-98f21154360d46ca9b6e1725f3903fd3.xml`

Successful quantitative evidence extraction, including complete absolute WAV paths, source hashes, and per-file test counts:

`E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\region-declick-samples-61cace062f9e4b84a57c636c0148f29c.log`

Auditable hard-cut WAV:

`E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\region-declick-red-e5af8fcb3a184de8b8e5e4a4d7b239a1\test_region_fades_nonzero_hard0\profile\cache\previews\region-v1-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-6000-132000.wav`

Corresponding faded WAV:

`E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\region-declick-green-92f4f8798f7440a1949cc12190edc8d9\test_region_fades_nonzero_hard0\profile\cache\previews\region-v2-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-6000-132000.wav`

The first sample-evidence extraction completed the main comparison but stopped on an overly long pytest-directory glob for the DC fixture. The corrected extraction above completed successfully; only its complete output is used as the final evidence log.

## Reproduce current regression

Run from `E:\zhaoshangqi\AI\soundseeker-model-kit`:

```powershell
. .\scripts\dev-env.ps1
$env:PYTHONPATH = 'src'
$run = 'region-declick-regression-' + [guid]::NewGuid().ToString('N')
& .\.venv\Scripts\python.exe -m pytest tests/test_selection_preview.py tests/test_region_preview.py tests/test_audio_clips.py tests/test_region_scheduler.py tests/test_preview_identity.py -q --tb=short --basetemp=".cache/$run" -o cache_dir=".cache/$run-pytest" --junitxml=".cache/$run.xml"
```

The baseline and red results describe the actual pre-implementation runs; rerunning the current code should produce the green behavior, not those intentional failures.

Before/after SHA-256 equality also confirms these non-owned files are unchanged:

| File | SHA-256 |
| --- | --- |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\audio_clips.py` | `0b5fb65cc64b769b7c3feb1c7be0d136a0b3bddafb9286119f1a618b3efdda3d` |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_audio_clips.py` | `bd063fd0d58de08116c1b69c9e86951c3d864d3d781b165af4f5437e9b5452ea` |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\dev-env.ps1` | `7c9977c4ccc45909ea78134b7ce772ef7080930dddd9d7611013002d97e090d6` |

## Follow-up: legacy fallback audition and interior fast path

The same bug also affects `DesktopService.prepare_clip` because a selection can use its `previewPath` before the complete proxy is ready. This path previously converted the already-published durable clip to an un-faded PCM16 audition WAV. It now reuses `_declick` with the same gain and rounding as region v2.

- The existing FFmpeg conversion still runs exactly once, against `result.path`, with the same sample-rate/channel/sample-format conversion. Only the disposable preview gains `-map_metadata -1 -fflags +bitexact` to omit header string metadata.
- Real tests first exposed libsndfile's refusal to open the original FFmpeg WAV in `r+`: `Cannot open file in read/write mode due to string data in header`. Removing only copied metadata or clearing the encoder field did not resolve it. The verified bitexact muxer option does. Comparing old/new pre-fade conversion outputs at 96 kHz/6 channels, 44.1 kHz/mono, and 192 kHz/stereo gave identical PCM arrays (max error 0), with only 34 header bytes removed in these fixtures.
- The owned `.partial.wav` is opened in `r+`, validated as stereo 48 kHz PCM16 WAV/WAVEX with the existing duration bound, then only the first/last edge windows are read and written. Overlapping short-region windows are split so no sample is processed twice.
- At most 480 frames total are read and rewritten (1,920 PCM bytes each direction), independent of region duration. There is no additional subprocess, full-file sample pass, artificial delay, full-proxy dependency, or new original-source read. This is bounded additional edge work, not a claim of literally zero wall-clock overhead.
- `result.path`, token, original frame boundaries/rate/channels, source identity, export bytes, and `artifact.json` are preserved. The final preview remains `clip-<token>.wav`; tokens are fresh per prepared clip, so this path does not reuse an older hard-cut region cache.
- Validation, short-read, edge-write, and publication failures remove only the temporary audition output; already-published durable exports remain intact.
- `_declick` now returns before allocating position/gain arrays when an entire block is outside both fade windows. `test_interior_block_skips_fade_array_allocation` fails if `np.arange` is invoked for a 65,536-frame interior block. Its red run failed as intended before the two-line fast path was added.

Fallback TDD: before implementation, `tests/test_selection_preview.py` produced **22 failed / 4 passed** in 4.94 s. The natural-end regression observed `[23900, -11950]` at both ends rather than zero. The initial `r+` attempt exposed the header issue above (**21 failed / 107 passed** across fallback and region tests); after the metadata-only correction, **128 passed** in 42.02 s.

Final combined verification: **229 passed in 78.05 s**, zero failures/errors/skips. Per-file counts: selection preview 26; region preview 102; unchanged audio clips 69; region scheduler 12; unchanged preview identity 20. Test-suite elapsed time includes fixture creation, FFmpeg, and machine scheduling and is not an export-latency measurement.

New fallback tests cover natural-end zero samples, 14 short/long frame counts, no extra decoder/full-proxy call, bounded matching edge read/write offsets, exact original export samples across rates/channels, invalid preview headers/durations, short reads, write errors, publication errors, and immutable source/export/manifest bytes within each request. The existing source-duration/resampled-rounding regression also passes.

Fallback numerical evidence, read from successful-run artifacts:

| Measurement | Hard-cut audition | Faded audition |
| --- | --- | --- |
| Frames / WAV bytes | 126,000 / 504,044 | 126,000 / 504,044 |
| First and last frame, L/R | 23,900 / -11,950 | 0 / 0 |
| Max padded sample step, L/R | 23,900 / 11,950 | 100 / 50 |
| Unchanged interior | 125,520 frames | Max error 0 |
| Changed frames | None | 478, edges only |

The corresponding durable export remains 126,000 frames, 48 kHz, stereo, with max sample error **0** against original source frames `[6000, 132000)`. Other original-rate fixtures retain exactly 71,111 export frames at 96 kHz/6 channels, 44.1 kHz/mono, and 192 kHz/stereo. Their audition frame counts remain the existing conversion's 35,556 / 77,400 / 17,778 respectively.

Exact follow-up evidence paths:

- Fallback red log: `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\selection-declick-red-f88f22bb9bfa415594839dd37bdddab4.log`
- Interior fast-path red log: `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\region-declick-interior-red-7fd874188a404e4e9ee1c21548dec7a2.log`
- Successful fallback/region log: `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\selection-declick-green-25f61c50bf7b4ac6920f822bbc29159c.log`
- Final combined basetemp: `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\selection-declick-regression-0f335ef440d24d028a0a65e5cd774746`
- Final combined log: `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\selection-declick-regression-0f335ef440d24d028a0a65e5cd774746.log`
- Final per-test results: `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\selection-declick-regression-0f335ef440d24d028a0a65e5cd774746.xml`
- Complete quantitative evidence and absolute WAV/export paths: `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\selection-declick-samples-61afcb9f51b4405ebde5d9274b47632a.log`

An earlier extraction wrongly required byte-identical source fixture files across separate runs; their decoded samples match, but file headers can differ. The successful extraction compares decoded source samples/rates across runs. The actual regression fixture separately enforces source, export, and manifest byte immutability before/after each individual request.

Content outside `prepare_clip` in `desktop_service.py`, after replacing that one method with a marker, has identical before/after SHA-256: `8b57c5ca721904e9664631720de16ee2786ea247a554d06c26d18958e3ee5aae`. The unchanged AudioClips implementation, original-export tests, and dev-environment hashes in the preceding table were verified again after the follow-up. No build was run; the backend patch is ready for the main agent's build and native listening checks.

## Remaining acceptance boundary

Verified: backend sample behavior on both loaded-region and legacy prepared-clip audition paths, local snapshot/cache safety regressions, scheduler integration, bounded edge-only fallback work, allocation-free interior blocks, and unchanged original export sample fidelity.

Not verified: native-device listening, end-to-end UI playback, manual pause behavior, persistent volume behavior, build/package output, or the full project regression suite. The backend envelope only addresses the generated region's start/end; stopping manually in its unchanged interior is a separate frontend responsibility. No perceptual claim of universally click-free playback is made.

# Bounded decode pipeline acceptance: 2026-09-29

## Changes

- Only two-file decode prefetch is retained. `AudioPrefetch` accepts depth 1 or 2 (direct-call default 1); scan runtime prefetch defaults to 2. A FIFO queue holds at most two submitted entries, uses at most two decoder workers and consumes results in input order. Changed-source checks, oversized synchronous fallback, bad-file advancement, cancellation and executor draining remain in place.
- No model, window coverage, resampling, aggregation, vector precision or search logic changed. Original batch-window inference is retained.
- Each prefetched file retains the existing 64 MiB source, 120-second duration and 64 MiB estimated interleaved float32 decode limits. Two decoders can account for up to 128 MiB of estimated interleaved buffers, plus mono/current audio/model/transient allocations. This is not a total-process-memory cap. Depth 1 remains available for resource constraints and comparison.
- The benchmark supports `--pipelines legacy,prefetch2`, records prefetch wait versus window/inference time, and refuses active production scans.

## Rejected experiments

Moving resampling into prefetch and rolling CUDA window admission did not show stable gains and were removed. Five-run results: legacy 97.817 s, prepared-only 103.911 s, combined 108.624 and 103.941 s, final legacy 108.561 s. These are not speedups. Report: `F:/SFX-Scan-Isolated-QA/window-ingestion-1790665140084678400/report.json`.

## Full-ingestion results

Same actual 240-file network directory from Assault Weapons PART2, approximately 5.2 GiB and mean duration 43.95 seconds. Each pass used a fresh isolated database and included real directory discovery, metadata, full unchanged CLAP encoding, UCS, vector/keyword persistence and finalization. OS/network caches were not flushed. Model hash verification is reported separately; process/UI startup, rendering and optional list preparation are excluded.

| Experiment | Mode | Seconds |
| --- | --- | ---: |
| Decode queue pass 1 | Two-file | 85.298 |
| Decode queue pass 2 | Legacy one-file | 89.754 |
| Decode queue pass 3 | Two-file | 69.622 |
| Final source pass 1 | Legacy one-file | 88.944 |
| Final source pass 2 | Two-file | 70.099 |

The final pair reduced elapsed time by **21.19%**, increasing throughput by **26.88%**, from 2.698 to 3.424 files/s. Prefetch wait/take fell from 25.133 to 7.746 seconds; window/resample/inference was 55.994 versus 54.351 seconds. Timings are nested, not additive independent stages. Earlier variation (85.298 seconds) means this is same-host/sample evidence, not a universal speed guarantee.

All accepted passes wrote 240 vectors and UCS classifications with zero failures. Saved vectors matched the original baseline element-for-element; labels/confidences/descriptions/keywords matched exactly. Source sizes and mtimes were unchanged. Million-file/24-hour throughput remains unproven (requires 11.574 files/s).

Reports: `F:/SFX-Scan-Isolated-QA/window-ingestion-1790665693155171300/report.json` and `F:/SFX-Scan-Isolated-QA/window-ingestion-1790665968880342900/report.json`.

## Verification

115 focused tests passed on final source, including real CPU CLAP/UCS smoke tests, exact prefetched samples/windows at 24/44.1/48/96 kHz, two-file queue bounds, cancellation, ordering, source changes, bad-file/discard handling, scan reuse and checkpoint regressions. Six new queue tests failed before implementation and passed afterward.

The first real 240-file benchmark was interrupted and rejected: production job `bd5699a3-a5b8-4270-a28f-8a5264345853` was simultaneously indexing on the same GPU. Its partial output at `F:/SFX-Scan-Isolated-QA/window-ingestion-1790664561116125800` is not performance evidence. Only the agent-owned test process was interrupted; production remained indexing.

The user manually paused production; zero active scans were verified before accepted runs. Final read-only check preserved paused progress at 1386/20908. Native computer control was denied, so no UI action or production database state editing simulated a pause/resume. User was notified to resume normally after testing.

User subsequently resumed. Read-only verification confirmed the same job is `indexing`, with 1386 vectors/UCS reused and 20907 metadata entries reused (one metadata failure skipped). The initial per-run discovery counters reset normally; prior vectors were preserved, not regenerated from zero.

## Resume acceptance

After production pause and no competing GPU test, reproduce with `.venv-gpu/Scripts/python.exe scripts/benchmark_window_ingestion.py --workers 4 --pipelines legacy,prefetch2` and `PYTHONPATH=src`. Use the normal application control to resume production afterward.

## Deployment

After the user's subsequent explicit release request, formal F: v31 was updated to candidate `prefetch2-release-20260929`. Packaged GPU/long-audio/bad-file/incremental/English/Chinese verification passed (`.cache/gpu-worker-qa-cfc9792ae6/report.json`, natural exit 0). The worker has 344 files; dependency inventory is unchanged, with only executable, pkg and base_library.zip changed. PKG SHA256: `cedbf3b3239fd1d086cc8ede97fe1be93562044a31943b3b6bf0c034b92cb12a`.

Deployment receipt: `F:/SFX-Desk-Personal/app-library-controls-v31/scan-worker-release-20260929.json`. Worker backup: `resources/worker-backup-20260929-152736`; database backup: `F:/SFX-Desk-Personal/backups/scan-worker-20260929-152736`. New desktop PID 37952 and worker PID 34924 were verified at the formal paths, with matching-session ready event at `2026-09-29T07:28:25.976909600+00:00`. Counts matched the backup: 5 libraries, 259530 audio rows, 321570 stored vector rows. Job remained paused at the per-run 154/19522 checkpoint. This is deployment/backend readiness evidence, not a new native UI audition. The old 0.1.32 installer patch artifact was not overwritten.

## Subsequent short-file profiling (not deployed)

After release, a separate real 48-file short-audio directory was tested with the formal two-file source pipeline: full ingestion 5.949 s first filesystem pass, 2.223 s second pass; vector/UCS/metadata parity and unchanged sources passed. Second pass spent 1.827 s in window/preprocess/inference but only 0.011 s waiting for prefetch. Report: `F:/SFX-Scan-Isolated-QA/window-ingestion-1790666976142933100/report.json`.

An isolated bounded-four-file inference prototype then measured real decode/preprocessing/inference only with warm model: serial-file runs 1.781/1.531 s, grouped runs 0.808/0.782 s. All 48 vectors matched element-for-element, source signatures unchanged. Report: `.cache/short-file-groups-1790667067095218600.json`; script: `scripts/benchmark_short_file_groups.py`. This is not full ingestion or an additional released speedup. Before production integration, grouped-file scheduling needs full indexer support for cancellation/search priority, per-file changed-source and corrupt-file fallback, mixed long/short files, ordered commits, and complete-ingestion benchmarks. Current formal release retains the proven two-file prefetch only.

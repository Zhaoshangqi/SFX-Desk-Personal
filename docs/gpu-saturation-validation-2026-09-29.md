# GPU saturation experiments and accepted scope

## Hardware and constraints

RTX 3060, 12 GiB VRAM. Actual ONNX input is fixed `waveform: float32[1,480000]`. The unchanged model cannot accept a true multi-window input batch. No model reshape, TF32, FP16, reduced windows, approximate retrieval or source-audio changes were made.

33 predecoded real windows in RAM, warm exact inference:

| Concurrent runs | Seconds, repeated |
| --- | --- |
| 4 | 0.492 / 0.497 |
| 8 | 0.408 / 0.395 |
| 16 | 0.384 / 0.359 |

All vectors match exactly. Sixteen-run throughput is about 25% lower elapsed time than four in this isolated measurement. GPU snapshots after sixteen-run measurements show 72–74% utilization and approximately 4.96 GB used, including other GPU allocations. These are instantaneous snapshots, not monitored peaks or sustained utilization guarantees.

Report: `.cache/gpu-saturation-1790670207167313900/report.json`.

## Rejected long-file changes

Same 240-file Assault Weapons PART2 directory, fresh isolated databases, four-file decode prefetch, exact stored vectors/UCS/metadata and unchanged source signatures:

- Four/sixteen/sixteen/four window concurrency: 79.109 / 79.289 / 83.616 / 83.138 seconds. No stable complete-ingestion gain.
- Experimental cross-file grouping of long-file windows: four/sixteen/sixteen/four took 83.517 / 84.595 / 89.360 / 82.552 seconds. The sixteen-run experiment was slower on this sample and was removed.

Reports:

- `F:/SFX-Scan-Isolated-QA/window-ingestion-1790670310577325400/report.json`
- `F:/SFX-Scan-Isolated-QA/window-ingestion-1790670749892234400/report.json`

These experiments exclude process/UI startup, frontend refresh and separately measured model hash verification. Filesystem caches are not flushed. Regression tests were not run concurrently. Nested timings overlap; do not add them. The withdrawn long-file grouping experiment is not reproducible with the final source; the report is retained as rejected evidence.

## Accepted short-file change

Keep long-file concurrency at four. For short-file groups only, choose up to sixteen independent calls when available GPU memory permits. Read GPU0 free memory once when creating the scan runtime, with a two-second timeout and hidden process window. At least 6144 MiB free selects sixteen, at least 4096 MiB selects eight; missing CUDA, missing probe, invalid output, timeout or less free memory keeps four. These are conservative admission thresholds, not a guarantee against later memory contention. Actual CPU sessions do not enter GPU grouping.

Keep the existing eligibility <=10 seconds and <=16 MiB source size. Actual multi-window audio always falls back to full waveform analysis. At most sixteen prepared short windows are retained; decode prefetch remains four. The group may fall back per-file on inference errors, and cancellation/source-signature validation remains active.

48 real Cinematic Metal/barbell_bar files, group four/sixteen/sixteen/four:

- 3.204 / 1.225 / 1.214 / 1.421 seconds complete ingestion.
- Exclude the first run from improvement claims because initialization/cache costs are visible.
- Compared with the final warm baseline, the two sixteen-file runs reduce elapsed time by 13.8–14.6%.
- Exact vector arrays, UCS labels/confidences, descriptions, keywords and source signatures all pass.

Report: `F:/SFX-Scan-Isolated-QA/window-ingestion-1790671174963277400/report.json`.

Production source now selects the short-group profile once per cached runtime. Low-memory/CPU fallback and explicit high-window API tests cover bounds and no model-initialization side effects. Sixteen-window concurrency is supported for experiments but is not the default long-file scan path.

## Release boundary

Expanded regressions: 166 passed in 50.28 seconds. Final real GPU integration test on generated mixed-length audio (44.1/48 kHz, ten valid files plus one corrupt file) completes grouped-off and grouped-on runs with ten written vectors and one local failure. Vectors, metadata and UCS match exactly; source signatures are unchanged. Report: `.cache/short-groups-mixed-1790671339881953400/report.json`.

Source-only, no formal F: v31 replacement or installer rebuild. No native UI acceptance is claimed. The requested 100-to-20-second complete-ingestion target is not achieved. More GPU occupancy alone has not removed full-pipeline waits.

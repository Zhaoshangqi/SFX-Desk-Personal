# Source-read bottleneck and rejected experiments

## Complete-ingestion experiments

Same 240 real files in Assault Weapons PART2. Four GPU window workers, sixteen-file short groups and unchanged exact vectors/search semantics. Fresh isolated databases; no concurrent regression tests. Model verification is separately timed; process/UI startup and frontend refresh are excluded. OS caches were not flushed.

- Single-open candidate combined header inspection and decode in one SoundFile handle, retaining original guards and cancellation. Legacy/single/single/legacy: 82.864/64.400/64.491/63.003 seconds. The first legacy discovery stage took 16.570 seconds versus about 3.9 seconds for warm runs. Do not call this a 22% improvement: compared with the final warm baseline, neither candidate run is faster.
- Decode queue four/eight/eight/four: 65.226/66.239/67.092/63.095 seconds. Increasing queue depth also fails to improve throughput.
- All eight runs compare stored vectors/UCS/metadata exactly and verify unchanged source sizes/mtimes.

Reports:

- `F:/SFX-Scan-Isolated-QA/window-ingestion-1790733627073851600/report.json`
- `F:/SFX-Scan-Isolated-QA/window-ingestion-1790734091676852900/report.json`

Both candidate implementations and their candidate-only tests/benchmark switches were removed after measurement. Current production source retains the prior four-file prefetch and original decode path. Do not describe today's lower warm timings versus yesterday's timings as code improvement.

## Read-only source isolation

Windows reports Z: as DriveType=4 (network mapping). Models/indexes on F: do not relocate the original Z: audio bytes. `scripts/benchmark_scan_source_reads.py` reads every byte of the same approximately 5.2 GiB sample with a bounded 4 MiB per-reader buffer. There is no audio decoding, resampling, GPU inference, metadata extraction or index write in the timed region.

| Reader threads | Seconds | MiB/s |
| --- | ---: | ---: |
| 1 | 62.416 | 85.54 |
| 4 | 56.595 | 94.33 |
| 4 | 58.978 | 90.52 |
| 1 | 56.220 | 94.96 |

Every pass checks total bytes read, and final source sizes/mtimes match. Report: `.cache/source-reads-1790734438736799600.json`.

This is observed throughput of the current read path with normal OS caching, not a direct physical-disk benchmark, a cold-cache measurement, or proof of a particular Ethernet/NAS hardware limit. It does demonstrate that reading these bytes alone currently costs nearly a minute even without model work, and four readers do not consistently beat one. Current complete ingestion of this sample at 63-65 seconds is already close to the observed byte-read duration, with overlapping decode/inference.

## Decision

Do not increase concurrency simply to show GPU utilization. Retain the verified previous implementation and the new read-only diagnostic. The 20-second complete-ingestion goal is not met. A controlled local-audio copy benchmark could distinguish the local pipeline ceiling from this network-source path, but no original audio was moved/copied and no storage/network configuration was changed in this turn. Such a result would apply to local-source ingestion, not prove that a first network import can be made equally fast.

Formal v31 and installer are unchanged. Final regression result is recorded in the plan.

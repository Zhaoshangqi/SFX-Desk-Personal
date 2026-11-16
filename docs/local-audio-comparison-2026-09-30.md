# Same-audio local versus network comparison

User authorized copying a sample to local storage for measurement. Reused the preceding 240-file Assault Weapons PART2 sample, approximately 5.2 GiB, rather than selecting easier files.

## Integrity and location

- Local copy: `F:/SFX-Scan-Isolated-QA/local-audio-1790734927973304700/audio`.
- Device confirmed live: Samsung SSD 990 PRO 2TB, NVMe.
- Copy plus SHA256 verification: 56.781 seconds. Every copied file matches the bytes read from the original. Original size/mtime signatures remain unchanged. A resumed harness run revalidated local hashes and signatures without recopying.
- Manifest and paired report: `F:/SFX-Scan-Isolated-QA/local-audio-1790734927973304700/manifest.json` and `report.json`.
- No original files moved or deleted. No formal library, index, model or application replacement. Copies are retained for subsequent tests.

## Complete isolated ingestion

Fresh isolated database each run. Discovery, metadata extraction, decode, unchanged CLAP, UCS and index persistence included. Copy/hash verification, process/UI startup, frontend refresh and separately timed model verification excluded. Normal OS caches retained; copies were read during integrity verification, so these are not cold-drive benchmarks. No concurrent performance/regression workloads were launched by this task.

| Source and settings | Run 1 | Run 2 |
| --- | ---: | ---: |
| Network, 4 GPU window workers | 64.985 s | 84.518 s |
| Local copy, 4 GPU window workers | 42.641 s | 42.535 s |
| Local copy, 16 GPU window workers, benchmark only | 35.041 s | 34.103 s |

Four-file decode prefetch and sixteen-file short groups are identical in all runs. Paired source order is network/local/local/network. Local sixteen-worker tests follow those four runs and use the first local database as an exact reference.

Local four-worker mean is 42.588 seconds; local sixteen-worker mean is 34.572 seconds, approximately 18.8% less elapsed time. Do not attribute all network-run variation solely to source reads: the slower network run also includes increased index-write and other timings. The local prefetch wait/take counter is approximately 0.017-0.023 seconds versus approximately 14 seconds for network runs; local remaining measured time is predominantly resampling/window preparation/inference. Counters overlap and must not be added together.

All six runs write 240 vectors and 240 UCS classifications, with zero vector/UCS failures. Source metadata descriptions are preserved. Network/local comparisons canonicalize paths to relative filenames (mapped Z: paths resolve to UNC) because file IDs are location dependent; vector arrays, UCS labels/confidences, descriptions and keywords match exactly. Copied-source sixteen-worker vectors also match the local four-worker reference exactly.

Local sixteen-worker report: `F:/SFX-Scan-Isolated-QA/window-ingestion-1790735420528353800/report.json`.

## Conclusion

Local source storage removes most read waiting and reveals a measurable benefit from sixteen-window GPU concurrency that was masked on this network sample. The twenty-second full-ingestion target is still not reached. Copying first is not a faster first network import: the approximately 56.8-second copy/verification must be added when the audio is not already local. This task measured configurations only; it did not enable sixteen-window long-file inference in the formal application.

# Scan scheduling experiments

## Scope

Twelve complete ingestion runs on the same2,662 real network audio files. Fresh independent databases; source discovery, metadata extraction, complete decoding/audio windows, exact verified fast-audio graph, UCS and persistence. Original audio and formal database/package are not changed. OS cache was not flushed. Timings exclude process/UI startup, frontend refresh and separately measured model hash verification. Overlapping stage timers cannot be added together.

Every run uses the accepted source-owned read-only status reader, metadata16, prefetch/decode4, short groups16, network durable commit16 and original float32 models. Each ABBA changes only the stated scheduling variable. The different baseline means below are workload/cache variation, not cumulative optimization gains.

## Results

| Candidate | Baseline seconds | Candidate seconds | Mean baseline/candidate | Decision |
| --- | --- | --- | --- | --- |
| Intra-op CPU threads2 to1 | 58.335 /63.846 | 61.705 /66.616 | 61.091 /64.160 | Reject:5.025% slower |
| ID order to short-first order | 66.838 /60.577 | 63.046 /64.826 | 63.708 /63.936 | Reject:0.358% slower, overlapping variation |
| Long-window GPU workers4 to16 | 65.702 /68.778 | 66.691 /68.547 | 67.240 /67.619 | Reject:0.564% slower, overlapping variation |

All runs match metadata/UCS and normalized vector uint32 raw bits exactly, with source size/mtime signatures unchanged. Identical nine malformed-metadata failures are skipped, with zero vector/UCS failures. No candidate is presented as a speedup.

Reports under F:/SFX-Scan-Isolated-QA:

- window-ingestion-1791524144710526000/report.json
- window-ingestion-1791524443567888300/report.json
- window-ingestion-1791524765156009100/report.json

Workspace summary:.cache/scan-scheduling-headroom-20261009.json.

## Findings and implementation boundary

The sample contains2,555 short eligible files and198 contiguous short groups,60 underfilled (12.90 files/group before batch-boundary effects). Sorting within prepared batches is plausible but does not improve full ingestion in this comparison. The bounded benchmark order helper retains original row objects/IDs and rejects unsupported orders; its observed red/green tests pass. Production scan ordering is not changed.

Increasing long-window concurrency mildly reduces some long-window inference timers but does not improve the complete ingestion path. Grouped inference remains approximately29–32 seconds in these measurements, including the short groups; further long-window work and I/O overlap mean this timer is not the complete GPU workload or a theoretical minimum. Existing two-thread and network four-window defaults remain.

89 focused scanner/tooling tests pass in14.58s, covering owned status reader, grouped embeddings, pipeline, commits, pause/cancel, checkpoints, progress, bounded storage policy and benchmark configuration. No new frozen package/update ZIP is built or deployed. Prior accepted source status-reader optimization remains; the existing update ZIP does not include it.

Formal worker pkg SHA256 verified unchanged:4830a92fcd395ab30d8b8d71f88da41a5a57abee9100bd001bcbaa03c78d0327.

## Remaining research

Current audio input is fixed[1,480000] with internal fixed reshape/attention batch semantics. True model batching is different from submitting more independent calls. It requires correctly transforming all relevant fixed shapes, retaining original weights and complete windows, proving original float32 raw-bit outputs and cancellation safety, and then measuring complete ingestion. No batched model, approximation or lower precision is enabled here. These experiments do not prove an absolute optimization limit, a universal completion estimate, native UI acceptance, or faster search.

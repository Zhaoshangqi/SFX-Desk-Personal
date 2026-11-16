# Scan status reader performance acceptance

## Scope and release boundary

Source optimization only. No new frozen worker, installer or update ZIP was produced in this iteration; the previously delivered network-headroom update is unchanged and does not contain this status-reader optimization. Formal deployment is unchanged. Native desktop throughput and a complete 37,369-file library run have not been revalidated under this candidate.

Preserve complete audio windows, original ONNX models, float32 vector bits, metadata/UCS, source mutation checks, task-state polling frequency, network durable commit size16, pipeline batch32 and bounded decode4. Do not retain AI processes after normal shutdown.

## Rejected or experimental controls

- Frozen-worker pipeline32/128 ABBA on2,662 network files:32=72.981/72.781s;128=74.808/72.891s. Wider batches provide no stable gain; keep32. Report: F:/SFX-Scan-Isolated-QA/network-package-qa-c5e5b31c0c/report.json.
- Parallel network group file checks: first ABBA serial77.150/67.910s, parallel65.934/67.548s; reversed BAAB parallel68.686/67.773s, serial67.765/70.413s. Warm runs overlap substantially; not a material demonstrated release gain. SFX_SCAN_GROUP_STAT_WORKERS retains serial1 default;4 is bounded experimental opt-in. All original checks remain and local validation remains serial.
- Group-check reports: F:/SFX-Scan-Isolated-QA/window-ingestion-1791522727226351500/report.json and F:/SFX-Scan-Isolated-QA/window-ingestion-1791523109341598800/report.json.

## Accepted source change

Each scan owns one read-only SQLite status connection on its scan thread instead of repeatedly opening a connection for active-state checks. Read operations use autocommit and explicitly close their cursors, so external pause/cancel state updates remain visible and no long-lived read snapshot is pinned. Foreign threads use the original independent connection path. Every scan exit closes the owned connection before finalizing task state. Writers and commit semantics are unchanged.

SFX_SCAN_REUSE_STATE_READER defaults to1. Explicit0 restores the previous per-check connection behavior.

## Complete ingestion ABBA

Report: F:/SFX-Scan-Isolated-QA/window-ingestion-1791523651314726000/report.json.

2,662 real network audio files, recursive discovery, fresh independent databases, metadata extraction, complete decoding/windows, verified exact fast-audio graph, UCS and vector persistence. Fixed metadata16/decode4/group16/prefetch4/network commit16; group-stat serial1 in every run. Only status-reader0/1 changes. OS cache was not flushed; timings exclude process/UI startup, frontend refresh and separately reported model hash verification. Timed stages overlap and must not be added together.

| Run | Status reader | Total seconds | Active-state check seconds |
| --- | --- | ---: | ---: |
| A1 | Original0 | 70.1713 | 3.9132 |
| B1 | Owned read-only1 | 64.6018 | 0.3417 |
| B2 | Owned read-only1 | 65.3388 | 0.3397 |
| A2 | Original0 | 68.4085 | 3.8325 |

Mean69.2899s to64.9703s: elapsed reduction6.234%, throughput gain6.649% (38.42 to40.97 files/s on this sample). This is not a twofold gain or a guarantee for other libraries. All four runs match metadata/UCS and float32 vector raw bits exactly; source size/mtime signatures are unchanged. Nine identical malformed-metadata failures were skipped in each run; vector/UCS failures remain zero.

GPU grouped inference remains a substantial component (~31–32s measured inside grouped calls, with additional long-window processing); eliminating status-open overhead cannot remove model execution cost. Further large gains require separately validated inference scheduling/architecture work, not simply larger batches or higher GPU utilization.

## Validation and formal state

79 focused tests pass in13.67s after default activation: owned-reader external state/read-only/thread/lifecycle/rollback, grouped embeddings, streaming scans, durable commits, cancellation, checkpoints, progress regressions and benchmark configuration. Default activation had an observed red/green test cycle.

Read-only formal verification: six libraries,296,899 audio files,536,075 physical vector rows and five completed jobs. Original five ONNX model hashes and manifest match the recorded baseline. Physical vector rows include retired generation mappings and are not the distinct searchable-file count.

Formal worker pkg SHA256:4830a92fcd395ab30d8b8d71f88da41a5a57abee9100bd001bcbaa03c78d0327. Manifest SHA256:b28ec97e15c71e359140f1171cc42ade8b6892b960fd5ad4e6704afcbc301525. Packaging and actual frozen-worker acceptance remain required before deployment of this source change.

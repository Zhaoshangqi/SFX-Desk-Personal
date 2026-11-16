# Exact vector throughput optimization

Goal: measure the current RTX 3060 bottleneck and improve ingestion without changing model weights, precision, windows, aggregation or search semantics.

Architecture: first profile real decoded windows independently from network I/O. CPU Resize dominates; increasing intra-op threads from 2 to 8 did not help. Evaluate bounded concurrent runs of the unchanged CUDA session. Keep inference order and cancellation checkpoints on the caller, cap outstanding windows, drain workers on errors, and retain serial execution for CPU and interactive runtimes. No CUDA Graphs are enabled. No deployment until validation.

- [x] Profile baseline 660 real-window inferences; distinguish stage throughput from complete ingestion.
- [x] Reject an ineffective thread-count-only change.
- [x] Validate bounded concurrent inference and exact vector parity.
- [x] Add failing tests for ordered output, bounded admission, cancellation, failure cleanup and serial default.
- [x] Implement scan-only bounded window concurrency; run targeted regression tests.
- [x] Compare fresh isolated complete-processing scans with identical input and output.
- [x] Record measured results and remaining million-file acceptance gaps.

Acceptance: do not claim 24 hours from repeated RAM windows or a small cached sample. Sustained full ingestion needs >=11.574 files/s for one million files, with distribution-dependent vector workload. Existing-library average estimate is 4.658655 windows/file, requiring about 53.92 windows/s before other work.

Additional measured bottleneck: the 240-file directory contains about 5.21 GiB, average 43.95 seconds, mostly 96 kHz stereo. The old 16 MiB / 30-second prefetch gate excludes most files. Expand to one file of at most 64 MiB source, 64 MiB estimated interleaved float32 decode, and 120 seconds. This is not a total process-memory cap; mono conversion, the current file and model allocations are additional. Over-limit or unreadable-header files retain synchronous decoding. Add regression tests before changing limits and validate separately from window concurrency. First native session inference remains serial to initialize CUDA algorithms before concurrent use.

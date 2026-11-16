# Owned model buffer experiment

1. Completed: catalog mmap timings regressed in three of four pairs; do not enable.
2. Completed: isolated C API experiment retains mapped model storage until session release; four full result hashes match. Preserve slow samples; no stable-subsecond claim.
3. Completed: lock-protected model-buffer ownership, failure cleanup and opt-in routing; 26 tests pass. Twenty descriptions and 162 model-output batches match byte-for-byte.
4. Completed: repeat measurements retain mixed full-search timings. Do not promote; the source experiment defaults off and formal launchers remain on v27. See `docs/verification/2026-09-28-owned-model-buffer.md`.

Design: use the same prepared ORT artifacts, prepacking, thread counts and scoring. The model session owns the copy-on-write mapping and ctypes buffer. Release native session before dropping the buffer or closing the mapping, under the existing run/close lock. Keep the old file-loading path and fallback. No resident service or changed audio/catalog data. Treat the previous bytes experiment's missing lifetime ownership as a hypothesis for its crash, not proven root cause.

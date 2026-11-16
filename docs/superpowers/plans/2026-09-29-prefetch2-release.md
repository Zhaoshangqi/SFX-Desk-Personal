# Prefetch2 formal release and next profiling

User requests merging the measured decode improvement into formal v31 first, then continuing speed optimization. Preserve production data and active scan progress. Do not silently replace the existing installer patch artifact.

- [x] Build separate prefetch2-release-20260929 candidate: 344 worker files, unchanged dependency inventory, only exe/pkg/base_library.zip differ.
- [x] Packaged GPU scan, corrupt-file, rescan and retrieval verification passed; .cache/gpu-worker-qa-cfc9792ae6/report.json, natural exit 0.
- [x] Deployed to F: v31; backup worker-backup-20260929-152736 and database backup scan-worker-20260929-152736. New desktop PID 37952, worker PID 34924 and matching-session ready event verified. Counts match backup: 5 libraries, 259530 audio rows, 321570 vector rows. Scan remains paused.
- [x] Short-file profiling completed: actual 48-file full scan 5.949/2.223 s; warm run inference dominates. Bounded group4 experiment decode/inference 0.808/0.782 s vs serial 1.781/1.531 s, exact vectors. Prototype not deployed; production integration and mixed-file/cancellation acceptance explicitly deferred to next iteration. User can now resume scanning in upgraded formal app.

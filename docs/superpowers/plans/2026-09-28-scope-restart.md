# Exact scope restart optimization

1. Completed: read-only rank-query experiment found inconsistent speed and cutoff ties; do not change BM25 ordering.
2. Completed: add bounded, revision-bound scope persistence, preserving SQL fallback, invalidation and cancellation; 41 regression tests passed.
3. Completed: two fresh-process comparisons preserved all eight full snapshot digests. Restart hits reduce scope loading; initial creation and total latency remain variable. See the verification report.
4. Completed later in the vector-overlap release: scope persistence is packaged in v27 with exact packaged-query checks. Native-window timing remains unverified; see `docs/verification/2026-09-28-v27-vector-overlap.md`.

# Fresh search receipt reuse

1. Completed: failing regression reproduces the redundant first-page receipt refresh.
2. Completed: first response reuses durable admission; pagination and status queries remain live.
3. Completed: 77 history/cancellation tests and 34 diagnostics/integration tests pass (overlapping suites). Four complete result hashes match. Simulated 500 ms receipt wait is avoided without skipping durable admission.
4. Completed: v28 build, source parity, exact packaged A/B, progressive/lifecycle and GPU/corrupt-audio gates pass. Both launchers select v28; 388-file inventory and v27 rollback retained. Mixed cold timings (3.458/5.326 seconds), remaining page-record I/O and limitations are documented in docs/verification/2026-09-28-v28-history-first-page.md. No user app restarted. Stable subsecond cold search remains unachieved; additional projection/model work is deferred, not claimed complete.

The first response can report the durable acceptance receipt as observed at admission, without waiting again for background projection. Do not weaken SQLite synchronous settings, skip journal writes, or return a snapshot when admission fails. Later status queries still report committed/failed states. Model-buffer experiments remain disabled by default.

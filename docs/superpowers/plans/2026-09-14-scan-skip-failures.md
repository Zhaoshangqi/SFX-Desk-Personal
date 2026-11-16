# Scan failure isolation

User-approved scope: bad files are recorded and skipped; remaining accessible files finish without manual retries. Preserve manual pause/cancel and fail visibly for database/output-storage failures. Do not resume or replace the running process automatically.

- Completed: reproduced metadata and unreadable-directory failures with failing regression tests; invalid-vector and stale-source coverage added.
- Completed: isolate file failures while preserving successful vectors, counters and source safety. Five failure cases reproduced before the fix.
- Completed: 38 focused tests passed and packaged GPU scan with mixed valid/corrupt audio completed successfully.
- Completed: published separate GPU v2 candidate, verified worker hash/launcher destination, updated GPU launcher. Production job remains paused; running process and CPU launcher unchanged.

Live evidence: current job is paused with the startup recovery message, not a recorded Python file exception. Its progress receipt contains 5 metadata failures and 2928 subsequently written vectors. This does not establish why the previous process exited; no matching Windows application crash entry was returned by the read-only query.

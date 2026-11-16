# Progress snapshot sharing failure

- Completed: live v3 desktop/worker PIDs unchanged, lifecycle log has no restart; task failed at atomic progress-file replace with WinError 5, not audio decoding.
- Completed: reproduced three failures, including a real Windows reader handle preventing replacement; non-permission storage failure test passed before the fix.
- Completed: implemented bounded replace retry, deferred publishing with visible warning, immutable memory-backed live status and permission-safe temporary cleanup; database/vector failures and pause/cancel controls unchanged.
- Completed: 37 regression tests passed; separate v4 GPU worker built and packaged test passed with actual CUDA inference, two indexed synthetic clips and one skipped corrupt clip. GPU launcher now targets v4 for the next launch.
- Deferred pending user approval: close/restart the running v3 app. No production scan was resumed; existing libraries/data remain unchanged.

The failing path is known. Which reader blocked that precise historical rename is not established. Existing status polling opens the same receipt through normal Python file I/O; reproduce that Windows sharing conflict in isolation rather than attributing it to antivirus without evidence.

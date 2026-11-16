# Native worker EOF diagnostics

This update captures an owned, still-running worker before terminating it after unexpected response EOF. Expected application shutdown does not capture a dump. It does not resume scanning or change audio analysis, models, indexes, or worker components.

Local output: `F:\SFX-Desk-Personal\data\logs\worker-dumps`. No upload is implemented. MiniDumpNormal includes thread/module information and can contain sensitive stack data and paths; it is not a full-memory dump.

Capture stops when three existing worker dumps or 64 MiB of existing worker dumps are present. This is a pre-capture quota, not a strict maximum single-dump size. Existing dumps are not removed automatically. Capture failure is logged and normal owned-process termination proceeds.

91 native worker tests passed, including a real Windows dump with thread/module streams and an EOF integration test proving dump completion precedes termination. The Windows virtualenv launcher retains pipe handles, so the EOF fixture uses its resolved base Python process to simulate a live target with closed stdout accurately.

Production deployment replaces only the main executable after normal shutdown, backs up the previous executable and a SQLite snapshot, and verifies database, worker executable/package, and model-manifest hashes remain unchanged. The receipt accompanies the main-executable update archive.

This is diagnostic deployment acceptance, not proof the intermittent production EOF has been fixed. A real subsequent failure still needs its lifecycle log and dump examined locally.

Deployment correction: the existing configured installation requires `custom-protocol` only. `portable-distribution` is reserved for a complete clean package with bundled WebView2 and package-local data; it must not be used for a main-executable-only update to this configured installation. The initial update used the wrong feature and failed before initialization because no bundled WebView2 exists. The deployment script now checks the configured data root and rejects the strict portable runtime marker before backing up or replacing anything.

Corrected acceptance: all 166 native library tests passed in configured mode. The production executable was launched for a short native startup check: its normal main window was confirmed, the worker spawn was logged in the original configured data directory, and the test instance was normally closed. Task-state/progress queries before and after matched, and no formal application/background process remained. This verifies native startup, not rendered-result or user interaction acceptance. Evidence: `reports/native-dump-configured-startup-20261014.json`. Corrected executable SHA256: `002ab99217c737e795b23beb9b6379d9e53b9932d2d57e9bfd6da3f05bd7e052`.

API reference: https://learn.microsoft.com/en-us/windows/win32/api/minidumpapiset/nf-minidumpapiset-minidumpwritedump

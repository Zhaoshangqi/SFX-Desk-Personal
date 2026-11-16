# Local pre-exit diagnostics

User authorized target-only local debugger attachment on 2026-10-14. No production executable, model, index or scan progress was modified. The running worker must have the exact formal executable path and the active desktop's PID as its parent. No name-only attachment is allowed.

Microsoft-signed CDB was obtained from the official WinDbg download and extracted to `.cache/exit-debugger/tools/amd64`; no global installation or registry debugger configuration was applied. Debugger telemetry and network symbol paths are disabled. No debugging server is exposed, and dumps are not uploaded.

The monitor sets breakpoints on RtlExitUserProcess and self-targeted NtTerminateProcess. On interception it logs registers, all-thread stacks and modules, saves MiniDumpNormal, and immediately detaches. External termination by another process is not guaranteed to traverse these breakpoints. Presence of an injected module is not evidence of causation.

The monitor stops after the first captured exit or desktop shutdown. Unexpected debugger prompts are logged and detached rather than left blocking the target. A `stop` file in the session directory requests safe detach; the normal application can continue afterward. Do not force-kill the debugger manually.

Controlled tests exercised ExitProcess(0), NtTerminateProcess(-1,7), and safe live detach. Both captures retained five threads, preserved their original exit codes, and excluded full-memory streams. The detached target continued responding. A policy test covers desktop-close monitor termination. These tests validate the diagnostic mechanism, not the real production-stop root cause.

Active session: `.cache/exit-debug-session-22f3bf2d`. Attachment confirmed armed for desktop PID 85404, worker PID 44868, debugger PID 53912; monitor PID 22088. The session path and status are local transient evidence, not an always-on service. Reopening after closing requires a new diagnostic session.

References:
- https://learn.microsoft.com/en-us/windows-hardware/drivers/debugger/
- https://learn.microsoft.com/en-us/windows-hardware/drivers/debugger/cdb-command-line-options
- https://learn.microsoft.com/en-us/windows-hardware/drivers/debuggercmds/bp--bu--bm--set-breakpoint-
- https://learn.microsoft.com/en-us/windows-hardware/drivers/debuggercmds/qd--quit-and-detach-

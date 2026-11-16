# Worker restart investigation

## Confirmed live observations

- Desktop PID 61948 began 2026-09-14 17:17:43 local; child PID 94608 began 2026-09-15 10:46:14. The window persisted while its child was recreated.
- Interrupted job a217a02b-6890-4d1e-ae65-4cacb4ee8a14 was in metadata extraction: 23432 processed, zero recorded failures. Its last source CREAHmn_Gasp Aggressive 03_B00M_ONE.wav was independently read-only probed: soundfile header succeeded, duration 4.588583333 seconds, metadata extracted.
- Existing worker.log has application request exceptions but no persisted native transport termination cause or exit status. No matching application crash record was returned by the queried Windows event window. This does not prove there was no crash.
- Code terminates the worker on terminal pipe/protocol errors and replaces it on a subsequent request. Recovery previously labeled all interrupted scans as application exits. Ordinary request timeouts do not by themselves terminate the worker in the inspected code.

## Diagnostic changes, not an established production root-cause fix

- Native lifecycle JSONL records timestamp, desktop/session/worker identities, original terminal error, pre-termination status, kill attempt and post-termination status/exit code in decimal and hex.
- JSON parsing errors include a debug-escaped prefix bounded to 160 characters; event reason is capped to 1024 characters. No full request parameters or full audio metadata payloads are intentionally logged by this addition.
- Enable Python faulthandler to inherited worker stderr. It is not guaranteed to capture every driver/process termination.
- Accurate interrupted-service wording also replaces legacy paused messages without resuming tasks or changing manual-pause/completed states.

## Validation

- TDD: recovery-message assertion failed before the change; failure-reason callback was absent before implementation; a later bounded-prefix assertion failed before adding prefix recording.
- Native worker suite: 87 passed, `.cache/worker-lifecycle-final-tests.log`. Includes a hidden child emitting non-protocol text, proving the diagnostic reason is recorded before termination, and existing timeout/late-response/ownership/cancellation tests.
- Python recovery/GPU configuration: 7 passed, `.cache/worker-recovery-tests.log`.
- Frontend build/typecheck passed; native offline release build passed with linker informational-output warning only. Logs `.cache/worker-diagnostics-ui-build.log`, `.cache/worker-diagnostics-native-final-build.log`.
- Actual hidden diagnostic desktop startup passed with isolated empty profile; `.cache/restart-native-20260915-v3/report.json`. Spawned/ready events and PID/path ownership verified. The test desktop and only its own descendants were terminated during cleanup. Initial harness attempt lacked the required existing SQLite file for a bound profile; bootstrap was corrected, not bypassed.
- Packaged GPU worker: `.cache/gpu-worker-qa-3d2abc2b71/report.json`, passed, subprocess exit 0; two good synthetic files indexed/classified and one corrupt file skipped. Actual CUDA provider confirmed.

## Delivery

Candidate: `portable-candidates/gpu-restart-diagnostics-20260915-v3/SFX Desk Personal`.
Desktop SHA256: C89F07907A8F8BBB249B5CC0DAA5DF9F632C91E57E626AAA32B04B46FE1BAFD1.
Worker SHA256: 442786CDDFC0A95442BB8502A50F22A2940A6DD0AF27F09AD828C631F86A2167.

After isolated validation, candidate binding points back to personal-data/default and GPU launcher points to v3. Production scan is not resumed and running v2 is not closed or overwritten. This is a profile-bound diagnostic candidate, not a clean portable ZIP. Actual production trigger attribution remains deferred until a failure is captured; injected non-JSON output is not claimed as the user's confirmed cause.

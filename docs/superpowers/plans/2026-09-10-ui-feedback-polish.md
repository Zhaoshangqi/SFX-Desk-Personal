# UI feedback and interaction fixes

**Goal:** Continue the approved cold-black/mint workbench by fixing misleading status information and result interaction bugs, without changing retrieval ranking or touching actual libraries.

**Architecture:** Keep changes in result presentation and background progress components. Preserve search snapshot ownership, playback, native drag intent and bounded overlays. No model/database/schema changes or dependencies. Use existing isolated packaged fixtures for native verification.

**Status:** Complete. Final1255 build,172-test integration and isolated native UI acceptance passed. Fixed launcher target/hash/data binding verified; original1135 package retained. No update_plan tool is available; this checklist tracks progress.

- [x] Investigate result loading/empty/error states, keyboard intent and stopped index stages; add reproducing tests before fixes.
- [x] Fix result feedback and keyboard intent locally; independent agent fixes stopped-stage feedback and completed history density.
- [x] Run focused and broader frontend regressions, typecheck and inspect changes.
- [x] Build a side-by-side UI-only candidate; run isolated native UI checks and inspect screenshots.
- [x] Switch fixed launcher only after verification; document evidence and remaining limits.

Acceptance: a pending request never announces no matches; a failed request is not presented as an empty success; old displayed results are explicitly identified while waiting. Keyboard activation must work after cancelled drag gestures, without turning native drag into audition. Stopped unknown stages do not animate as ongoing work. Old completed progress cards do not bury current information. Existing snapshots and waveforms are not reset by status UI changes.

# Cancelled task visibility v30

Confirmed cancelled scan tasks are excluded from the progress panel, its history,
summary task counts, failure counts and stale job action errors. Cancelling tasks
stay visible until the backend confirms termination. Paused and failed jobs stay
actionable. This is presentation-only: persisted tasks, indexed audio and the
status controller's terminal-transition refresh logic are unchanged.

Regression evidence: three new tests failed before implementation, then the
IndexProgressPanel, App.index-jobs, App.status and App.library-workspaces suites
passed together (135 tests). TypeScript/Vite build and offline Rust release build
passed. Rust emitted an existing linker warning.

Deployment: F:/SFX-Desk-Personal/app-library-controls-v30. File hashes and prepared
model bindings verified during staging; manifest: .cache/library-controls-v30-manifest.json.
Both project launchers target v30 for the next launch. The running v29 app was not
closed or modified. No scan was started and no user library was removed.
Native visual acceptance remains unverified; automated rendering tests passed.

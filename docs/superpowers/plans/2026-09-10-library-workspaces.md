# Fast startup and library workspaces

**Approved design:** Existing libraries form named logical workspaces. Switching scopes searches only that group's libraries, without audio copies or rescans. Newly imported libraries can join the current group. Keep four regions and blue-gray styling.

**Architecture:** Preserve exact ranking and complete search snapshots. Backend validates explicit library-id sets and computes category counts over complete snapshots; frontend exposes named groups, applied scope and removable result-category chips. Startup optimization is evidence-led, never skips identity/schema validation or rescans user audio.

**Safety:** E-drive dependencies/cache only. Original SoundSeeker/index and actual personal profile remain read-only during development. Isolated fixtures for writes, scans and native QA; do not close the user app. No commits/installations.

## 1. Diagnose and establish contracts (completed)
- [x] Trace startup request ordering, native/store initialization, and first catalog page; reproduce slow paths in isolated data.
- [x] Define exact category facets and persisted library-group contracts; add failing tests.
- [x] Identify clipped select padding/height and simplify history without losing operations.

## 2. Implement backend and UI (completed)
- [x] Implement measured startup fix with regression/performance evidence.
- [x] Persist named groups and validated multi-library filters; empty groups must fail closed to zero, never all libraries.
- [x] Return exact category counts for complete results, including durable snapshots and pagination; chip clicks refine the parent snapshot.
- [x] Integrate workspace selector/management and new-library membership; distinguish historical scopes from current workspace.
- [x] Show history actions directly, readable filters, and move original-index import card to its own explicit entry.

## 3. Verify and publish (completed)
- [x] Review scope/ownership, source safety, and upgrade compatibility.
- [x] Run focused and full frontend tests, scoped backend/native tests, and build.
- [x] Verify isolated packaged startup, workspace/category actions, layout at three sizes, waveforms and progress.
- [x] Record limitations and switch launcher only to a verified candidate; preserve prior packages.

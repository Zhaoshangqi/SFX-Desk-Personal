# Personal-record backup and recovery

The already approved local-full-version specification includes local backup/restore of favorites, tags, playlists, saved searches and settings. This implementation also includes saved layer projects and effect presets. It is not an audio/model/vector backup and does not narrow the remaining full-product scope.

## Contract

- Export a versioned, size-bounded JSON envelope with a SHA256 checksum and an atomic, collision-free filename. Read personal records in one SQLite snapshot; do not copy a live database/WAL pair or access source audio.
- Store referenced file identities and library roots, not assumptions that integer IDs survive a new scan. Match exact normalized path plus size/known mtime, including indexed offline files. Allow explicit old-library-to-current-library mapping for moved roots. Unresolved/changed references block restoration instead of silently discarding records.
- Restore preview validates every table, reference, nesting depth, effect/project setting and search option. Preview returns counts, conflicts and missing identities; it must not mutate the database.
- Offer merge (keep conflicting current values, union tags and playlist members) and replacement of only the declared personal-record tables. Both require an explicit preview token; changes to the backup or relevant database state invalidate the token.
- Before either restore, save a verified recovery backup under the owned E-drive data root. Apply in one IMMEDIATE transaction; errors roll back everything, and record the restore identifier/result transactionally for safe retry recognition. Never change indexed audio, vectors, source files, library roots or running jobs. Bump existing collection/project revisions rather than allowing stale open editors to overwrite restored values.
- UI: choose export folder or backup file, select mode and optional library remaps, inspect preview/missing/conflict information, explicitly confirm. Refresh workspace records after success. No silent replacement, installations or C-drive writes.

## Execution

1. Completed: backend roundtrip/remapping, conflict rules, stale preview, rollback, nonoverwrite publication and retry tests passed. Added structural corruption tests and a red/green boundary test preventing source-root probing; their final reruns are part of the regression gate.
2. Completed: backup panel and native file chooser; connected preview-before-confirmation and stale-input tests passed. Frontend full suite is 13 passing tests and the production build passes.
3. Completed: actual packaged worker and desktop passed backup/recovery/reload tests on isolated E-drive data. Extended runtime acceptance proves stale collection/project edits are rejected after deleting records, restarting the worker and restoring again. Source hashes and owned-process cleanup pass; screenshot inspected and artifact hashes recorded. Independent review's three findings were reproduced, fixed and re-reviewed.
4. Completed: final Python full suite 73 passed in 679.92 seconds; frontend 14 passed; Rust 25 passed with two intentionally ignored child-fixture entrypoints. User instructions, review fixes, final runtime/binary evidence and remaining full-version gaps are recorded in the completion checkpoint. This completes this implementation plan, not the full personal-application goal.

Future changes to persisted project/preset schemas or personal-record tables must introduce explicit backup-version migration. Do not silently change the version-1 canonical contract and thereby reject valid older app-generated backups.

Validation uses existing pytest/Vitest/Rust commands through `scripts/dev-env.ps1`. No new dependency, branch or commit is needed. The application’s imported SoundSeeker index remains separately owned; SoundSeeker itself is not started or stopped by this work.

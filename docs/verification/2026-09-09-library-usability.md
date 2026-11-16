# Library usability hotfix — 2026-09-09

Focused scope: stable personal data across preview updates, cheaper unchanged import, compact search history and Chinese UCS labels. Full57/R2–R9 remain open. The unrelated KB-01/KB-02 experimental benchmark proof tests remain deferred and red; no claim that the entire repository pytest suite passes.

## Preserved data and boundaries

- Source is the user's closed0445 personal profile, not the running original SoundSeeker. `scripts/prepare_personal_profile.py` opens both existing ownership leases read-only with FILE_SHARE_READ, denying concurrent desktop/worker ownership while copying. Original SQLite main/WAL/journal/SHM bytes are pinned read-only; only the destination rebuilds SHM.
- The new stable profile is `E:\zhaoshangqi\AI\soundseeker-model-kit\personal-data\default`. Source files are byte-checked again before publishing the staging directory. Report: `personal-data/default/profile-copy-report.json`. Old package/data remain intact; no D-drive originals/audio writes, installations, C-drive writes or desktop/browser/DAW/OLE/clipboard actions.
- Only copied `vector_generations.matrix_path/ids_path` and owned preview proxy paths are remapped. Source audio paths are unchanged. The copied main database migrates6→7; do not open this profile with schema6 or earlier software. Rollback uses the preserved old package and its separate original data, not the upgraded copy.
- `scripts/verify_personal_profile.py` opens/closes the new service twice:157738 files,157518 vectors, original source identity79af96f49f1c07e2. Saved personal table contents and search-tree/history records match before/after;639/639 populated UCS facets have category/subcategory translations. Evidence: `.cache/personal-profile-verification.json`. This is backend restart evidence, not native UI restart acceptance.

## Import correctness

- First/changed imports batch metadata and FTS, preserve all13 metadata fields and ordered vector identity, activate transactionally, and never initialize CLAP for label display.
- Unchanged reuse requires model/source/owned-copy hashes, generation configuration, ordered local/source/library ID mapping, original path mapping and FTS content correspondence. It does not copy/rebuild another generation or issue catalog DML. Damaged mappings/content fall back to full validated import.
- Removed source rows become unavailable rather than deleting personal favorites/history references; category facets exclude unavailable rows. A late source change rejects before transaction commit rather than reporting failure after activation.
- Independent review found three issues (path/FTS false reuse, removed records, late validation after commit). Each received a failing reproducer and fix; bounded rereview reported no unresolved findings. This is not a claim of exhaustive review.

## Verification evidence

- Backend base regression run: `.cache/library-usability-backend-regressions.log`,125 passed,414.61s. This preceded the final review corrections; the follow-up specifically covers their final import behavior.
- Final targeted import/store/profile corrections: `.cache/import-usability-review-green.log`,28 passed,124.94s; preceding four expected failures: `.cache/import-usability-review-red.log`.
- Profile copy:5 passed; malformed/missing dictionary and case-insensitive fallback tests included in import regressions.
- Frontend:839 tests in43 files, typecheck passed. Details and red/green logs: `reports/library-usability-frontend/verification.md`. Layout is DOM/stylesheet-tested only; native rendering and actual listening remain user acceptance tasks.
- Native/profile and canonical-schema prerequisite: worker report184 Python and22 Rust tests passed. Exact logs under `.cache/library-hotfix-*` and `.cache/keyword-schema-kp02-*`; strict unknown/missing profile fails rather than silently using an empty replacement.
- Final native full suite: `.cache/library-usability-native-full.log`,209 passed,3 explicitly ignored fixture/helper tests, exit0.
- Final full-scale validation: `.cache/import-usability-e7555dd7647943abb0b70a8920148b34/report.json` and `.cache/import-usability-fullscale-final.log`, exit0.157738 catalog rows/all13 metadata fields,157518 ordered vectors and FTS integrity match the owned source; source hashes unchanged. First import39.191s; unchanged import3.815s including model hash checks. One measurement per case on this machine, not a p95 guarantee, not an old/new version speed comparison. The strengthened content checks supersede the preliminary1.761s reuse measurement.
- Focused packaged Worker: `.cache/import-usability-e7555dd7647943abb0b70a8920148b34/packaged-import-report.json`, exit0. Actual frozen Worker sees157738/157518 in the isolated QA profile,639 translated facets and unchanged generation reuse in3.845s; normal EOF exit. It never opens the actual personal profile or desktop UI.
- Broad packaged Worker: `reports/packaged-worker-2026-09-09-104825.json` and `.cache/library-usability-packaged-full.log`, exit0. Real synthetic-fixture CLAP/UCS, keyword/semantic/external-reference retrieval, exact clip samples, backup/restore, scheduling/cancellation and model-free persisted-tree restart pass. Source unchanged; desktop/clipboard/DAW delivery remains untested.

## Delivery contract

Delivered candidate: `portable-candidates/library-usability-20260909-1045/SFX Desk Personal`. Both App and Worker rebuilt with `-DataRoot` pointing to the stable profile, side-by-side without overwriting0445. Build log: `.cache/library-usability-build.log`, exit0. A non-fatal Rust linker informational warning is present. App SHA256:`c6693e18d82d3f577483a267ea7b5fb139b67dcb3efcd0a0aac4266d2e2e42bc`; Worker SHA256:`794e13de2652d49c7daa7f0c42ae0503a17c74955a6b87dc2fecffd121d7a76d`.

`Start-SFX-Desk.cmd` is the fixed user entry. It has not been executed by the agent. `data-location.json` is strict version1 JSON; explicit environment override keeps precedence (current tool environment is unset). Future candidates must keep this explicit data binding and update the launcher; do not revert to unrelated per-candidate empty data roots. Package usage instructions explain schema7 rollback boundaries. Final readonly hash comparison confirms the0445 App and main database still match their pre-copy bytes.

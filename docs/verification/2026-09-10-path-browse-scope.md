# Path navigation scope regression

## Root cause and scope

The supplied screenshot shows Air36 but zero central results. Read-only SQL against the actual default profile confirmed36 available files all directly under its indexed UNC root. The active saved node had empty query, that Air library/path, AND leftover UCS `VEHBike`. Reusing the production `path_prefix_filter` with read-only/query_only connections matched36 without UCS and0 with it. No original/source access, scan/import, schema changes or profile writes were needed for diagnosis. The user app PID52568/1342 was not driven, restarted or killed.

`PathBranch` and library choices previously called a merge-filter action: switching to a folder kept previous category, query, technical filters and within-result parent. Hidden advanced state therefore silently changed folder browsing into an intersection, while navigator counts represented the full index.

## Fix

- Directory roots/children and library selection request a fresh browsing scope. Only the chosen library/path is retained; prior category/query/reference/format/favorite/tag/playlist/duration/within-result state is discarded.
- A scope reset now replaces filters instead of merging them, also fixing omitted numeric filters surviving “全部资源”. The existing root reset path forces a new request rather than restoring an old zero-result node.
- Explicit “应用筛选 / 结果内搜索” still combines filters and searches within the new folder result. Category/tag/favorite/list interactions, ranking, models, worker and schema remain unchanged.

## Evidence

- Focused red: `.cache/path-browse-red.log`,6 failed/23 passed. Focused green: `.cache/path-browse-green.log`,29/29.
- Native old1342 red with hidden stale conditions: `.cache/library-progress-packaged-20260910T054342Z-de6b49c4a615/data/library-progress-ui-949081d4c22443d0ad290d6e872603fa/report.json`. Fails because folder click retained previous query; no scan started, source hashes/owned process cleanup checked separately in report.
- Initial broad frontend run:1099/1100; the one failure was Workspace's old explicit expectation that folder selection retain the previous query and parent. Updated that test to the corrected folder-browse behavior and retained an explicit refinement assertion inside the new folder. It is a changed behavior contract, not an unrelated timeout relaxation.
- Current UI-only package1417 built with SkipWorker. App SHA256 `ad45b39883c1c6a51de628c90315cfaaebb49a62c249d83d3eb914fe06a318bf`; worker SHA256 `ed6af385f95f12e5c499fa35310e333ef7ba808dcd6240f6c67e334db67c9544`, identical to1342. Same default E-drive data binding; no installation.

## Final acceptance

- Typecheck passed; final full frontend56 suites/1100 tests passed in71.52s, `.cache/path-browse-typecheck-final.log` and `.cache/path-browse-frontend-final-2.log`. The intervening broad run overlapped native QA and hit the existing App.reference5000ms timeout; all other1099 passed. No production change or timeout relaxation was made; same-code standalone full rerun passed.
- Native first1417 run passed all three path/library/all-resource assertions and waveforms/keyboard checks, then failed at the unrelated final screenshot capture (15s). Failed report retained at `library-progress-ui-f30f44728a734ba5a7e875652b666dfd/report.json` under the same isolated profile; sourceUnchanged true and no residual owned PIDs. Did not mark that partial run successful.
- Same package/helper rerun after frontend tests completed passed: `.cache/library-progress-packaged-20260910T054342Z-de6b49c4a615/data/library-progress-ui-fd562c52fd2549faa8c1689920255bd0/report.json`. passed/uiChecksPassed/sourceUnchanged true, error null, cleanup exit0, no owned PIDs remaining. All3 folder/library/all-resource requests used empty query, exactly the intended filters, no parent/snapshot reuse and returned3 actual fixture files. Numeric and category fields reset in the actual UI.
- True thumbnail RPC/SVG checks,1280/1440 layout, source audition/Space/Home/End, history/scan-progress/facet-refresh preservation also passed. Screenshot10-path-browse-1 visually inspected: selected directory count3 and three visible central rows.14 helper safety tests passed.
- The fixed launcher now selects1417, verified exact executable/hash/default E-drive binding;1342 retained. No actual user app was driven, restarted, killed or automatically opened. No claim of actual user-UI36-result verification, large-library performance changes, native listening or REAPER drop revalidation; actual36 versus0 is read-only catalog evidence, while UI changes use isolated three-file fixtures.

# Visible Workbench Implementation Plan

> Use subagent-driven-development for independent history, progress, and palette changes; integrate and verify in the current task. No commits or installations.

**Goal:** Deliver the approved charcoal/blue-gray, four-region desktop workbench with visible common controls.

**Architecture:** Retain App's search/column ownership and native APIs. Reorganize presentation into persistent navigation, explicit refinement, grouped details, and dedicated management tabs. Reuse the packaged Python worker unchanged.

**Tech Stack:** React, TypeScript, CSS, Vitest, Tauri, isolated Python/Playwright native QA.

## 1. Baseline and contract (completed)
- [x] Inspect the current component structure, read applicable skills, and record the user-approved design.
- [x] Add failing tests for always-visible search history, progress stages, and workbench controls without nested disclosures. Workbench red: three expected failures; green: four contract cases now pass.

## 2. Independent components (completed)
- [x] Convert SearchHistoryDrawer/SearchTree compact presentation into a bounded inline history, preserving all search-node actions. History component: 20 tests; startup/header and visible-workbench checks: 24 passed.
- [x] Add summary/page IndexProgressPanel presentations with visible stage counts and explicit management navigation, preserving owner-safe actions and errors. Component/controller checks: 92 passed.
- [x] Replace green palette and waveform colors with blue-gray tokens, checking for hardcoded green styling. Palette/waveform checks: 161 passed.

## 3. Workbench integration (completed)
- [x] Reorganize App.tsx into explicit main, batch, and library/index workspaces. Move common query/refinement/actions out of floating disclosures.
- [x] Show applied scope with removable filters; distinguish it from draft edits and keep top-level versus within-results semantics.
- [x] Show grouped file information/path and maintain bounded four-region sizing and keyboard behavior.
- [x] Update intentionally changed layout assertions without weakening search/transfer/scope tests. Retrieval workflows: 107 passed; header/workbench: 36 passed; index-action/history: 98 passed. Review caught and fixed history clipping/deep indentation and lost pending-action state across page switches.

## 4. Acceptance and packaging (completed)
- [x] Run focused tests, then full frontend tests and typecheck sequentially with `. scripts/dev-env.ps1; npm.cmd --prefix desktop run test:run` and `npm.cmd --prefix desktop run typecheck`. Final frontend: 59 suites / 1151 tests passed in 101.37s; focused typecheck passed. Static re-review closed all three findings without residual P1/P2 findings.
- [x] Build a fresh UI-only candidate with `scripts/build-personal.ps1 -SkipWorker -CandidateName visible-workbench-20260910-ui2`. Production typecheck/frontend/offline native build passed.
- [x] Update the owned native QA harness for the approved visible layout; verify path scope, real waveforms, keyboard/playback and panel geometry with only the isolated three-file profile. Final report `library-progress-ui-975a20cf69b84d6783cecb76135fcaee` passed with source hashes unchanged and no owned processes left.
- [x] Inspect captured native screenshots at reference and smaller desktop sizes; fix clipping, overlap, and unreadable colors before acceptance. Checked 1920x1024 and 1280x900 screenshots plus batch/index pages; automated geometry also passed 1440x900.
- [x] Record measured results and limitations in `docs/verification/2026-09-10-visible-workbench.md`, verify unchanged worker hash, and switch Start-SFX-Desk.cmd to the verified ui2 candidate. No user app was restarted.

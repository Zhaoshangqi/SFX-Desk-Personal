# Playback responsiveness and retrieval diagnosis

Continuation of the approved independent personal desktop, not a redesign. User clarifies that audio remains continuous; the visible UI is jerky. Prior1235 build is the baseline and must remain available. No original app/index changes, live profile QA writes, installs, native GUI/listening/DAW automation or C-drive artifacts.

| Step | Status | Evidence/output |
|---|---|---|
| Measure rendering and preview latency | completed |Synthetic12s/60s/90s previews cold385/173/345ms, warm1.7-2.4ms and no repeated decode; App repro shows5 play/resumes cause5 unnecessary hidden-organization reads; frontend measures media-clock repaint separately|
| Repair confirmed hot paths | completed |Waveform RAF/cached geometry, hidden-organizer read suppression and guarded150ms scroll coalescing implemented with focused tests; code frozen for integrated verification; independent final scroll review remains delivery gate|
| Validate retrieval metadata fidelity | completed |A/B rejected for shipment: no recall gain, armor leader worsens3to5, Chinese unchanged; verified preserved values/IDs and sharedlexicalgate cannotexplaincontrols; actualAIaccuracy/parity explicitlydeferred, notmarkedfixed|
| Regress, package and document limits | completed |Parent961frontend/58focusedPython pass; independentwave/scrollreviewclosed;1418build+bothfrozenCLIacceptancepass;launcherusesexistingprofileand1235preserved; nativevisualacceptance, existinginflight-disposedurabilitygap and exactoriginalAIaccuracy explicitlydeferred|

Parent immediately measures preview backend and App-triggered requests. Frontend worker owns WaveformPlayer/clock/geometry and tests. Retrieval worker owns new projection/diagnostic modules/tests; no shared desktop_service edits without coordination. These independent slices use disjoint files; tests/measurements are bounded to avoid artificial CPU contention. Root source is not a Git repository; no commits/branches.

Prefer no behavioral change to audio decoding unless a measured waiting-time issue justifies it. Do not reduce waveform channel correctness or source-frame coverage to make benchmarks look faster. Drive visuals from actual media time, not an invented timer; suspend animation when not playing and protect source/region lifecycle. New search logic requires explicit evidence about candidate coverage/ranking and compatibility with current keyword/refinement/path semantics. Tests prove contracts, not human relevance or native frame rate.

# Visible blue-gray workbench

Approved in conversation: retain the four-region layout from the supplied SoundSeeker screenshot; replace mint/green with charcoal, slate, and soft blue. Common tasks must not depend on nested floating windows.

## Scope

- Keep SFX Desk branding, the existing local backend, retrieval algorithms, indexed data, native transfer, and waveform scheduling.
- Use a compact permanent search bar. Global search still resets scope; explicit result refinement preserves the selected snapshot. Show applied filters separately from unsubmitted controls.
- Display a bounded, independently scrolling search history above the category/path/library/list navigator. Keep node persistence, branch operations, and multi-column behavior.
- Place a visible refinement/filter strip above the central results. Preserve real thumbnail waveforms and table selection/keyboard/drag behavior.
- Display file properties, descriptions, tags, UCS, and path in grouped right-hand sections without a location disclosure.
- Keep the multichannel player at the bottom. Show metadata/vector/UCS status summaries without opening anything.
- Give library/index management and batch search explicit workspace tabs. Keep advanced diagnostic details out of the daily search surface; errors and degraded states remain visible.
- Preserve 1280x900, 1440x900, and 1920x1024 usability; history growth must never reduce the results/player height. Do not fabricate artwork for libraries without artwork metadata.

## Safety and verification

All development/build/QA data stays on E:. Original SoundSeeker and its index are read-only. Do not open the actual personal profile for automated testing or restart the user's app. Test with the existing three-file isolated QA profile, then switch the fixed launcher only after tests, build, and native visual/interaction checks. No installations or commits.

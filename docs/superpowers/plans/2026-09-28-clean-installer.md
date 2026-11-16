# Clean installer release gate

User approved: full offline personal installer, empty initial library, selectable
installation drive including C:. Do not modify the current F: profile or stop it.

1. Audit frontend/backend lifecycle and packaging regressions.
2. Remove author-specific runtime drive restrictions, retaining canonical-path,
   ownership, source-file preservation and network-path safety checks.
3. Build isolated clean desktop, GPU/CPU worker, models and fixed WebView runtime.
4. Build per-user installer with shortcuts; uninstall preserves user-created data.
5. Verify fresh install, synthetic import/search/preview, restart and uninstall in
   an isolated directory. Keep the shipped payload empty and hash every file.

Same-host isolation does not establish clean-VM or other-GPU compatibility.
Existing model license notes limit this artifact to personal use, not a public release.

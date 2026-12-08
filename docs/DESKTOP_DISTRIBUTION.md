# Windows online distribution

SFX Desk keeps the full Inno Setup installer and the guarded Inno update
transaction. The public bootstrap is a single Windows executable; it fetches
the split installer files and does not ask users to move or choose volumes.
The app checks the same signed catalog from About, stages the selected patch,
and asks before restarting.

## Release sequence

1. Get the Windows public RSA blob from the release signing environment. Set
   its lowercase hexadecimal representation as
   `SFX_DISTRIBUTION_PUBLIC_KEY` at Cargo build time. Build both
   `sfx-desk-personal` and `sfx-desk-online-setup`. Build the registered
   distribution with `custom-protocol,portable-distribution`, and the
   separately bound profile build with `custom-protocol`. Do not use the
   `distribution-qa` feature for release binaries.
2. Stage and audit the normal portable payload without any installed `data`.
   Compile `scripts/clean-installer.iss` with `SpannedInstaller`,
   `NonSystemInstall`, the current `ReleaseVersion`, and the exact staged
   payload. Place the setup EXE and its ordered numbered volumes together.
   All downloaded assets must be under 2 GiB each.
3. Run `scripts/build-desktop-update.ps1` for each supported starting
   version and install layout. The previous and next directories are
   verified snapshots of program files only, not user installs. Use
   `registered` for the official installer, `bound` for a program with
   a separate data-location file. The bound build uses system WebView2;
   only the registered patch verifies the bundled WebView2 executable.
   Include the output EXE and preserve each
   `update-entry.json` for the catalog. Routine patches keep the existing
   model/runtime payload. If that payload changes, the routine patch must
   not claim compatibility.
4. Create the catalog body with schema `1`, stable `version`, plaintext
   `notes`, an `update` array of generated entries, and an `install` array
   containing `{name, bytes, sha256}` for the setup EXE followed by volumes
   1, 2, and so on. Run `scripts/sign-distribution.ps1` with the Windows
   user-scoped DPAPI key file in `SFX_DISTRIBUTION_PROTECTED_KEY_PATH`. A
   dedicated signing environment can instead supply an RSA XML file
   (3072 bits or longer) in `SFX_DISTRIBUTION_PRIVATE_KEY_PATH`. Keep the
   private key outside source control. Only the public blob is compiled in.
5. In the GitHub Release draft, upload the setup volumes, direct patch
   EXEs, `SFX-Desk-Personal-Online-Setup.exe`, and the signed
   `sfx-distribution-v1.json`. Do not mark the release latest until all
   artifacts and the catalog have been verified together. Clients resolve
   this catalog from the repository's latest public release and derive
   immutable asset URLs from its signed version and names.

Keep the old download entries for recovery. 0.1.40 and earlier still need
one manual bridge update before their About dialog can check. When a later
release omits a direct patch for a starting version and layout, the app
reports that there is no compatible direct patch instead of guessing or
running a fresh installer over the user profile.

## Safety and offline verification

- First installation requires a new directory on a non-C local fixed disk.
  Files download to staging on that disk and are verified before Inno starts.
- The updater checks the installed program's exact base hash and layout.
  The UI has no way to supply a command, URL, install path, or executable.
- Inno waits for the expected main process, checks the original program
  files, and replaces only the signed patch's staged files. It reopens the
  application only after applying and verifying the update. Rollback
  backups stay in the program folder, outside the profile and index.
- No key is required to start or use the offline application. A default
  developer build with no key shows that the update channel is unconfigured.
- The optional `distribution-qa` feature is a debug-only file transport
  for synthetic fixture assets on a non-C drive. It still verifies the
  signed catalog and every artifact. Optimized builds never use it.

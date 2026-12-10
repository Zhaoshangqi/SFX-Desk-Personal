# Patch-only release preflight

**Two separate entry points:** [First install](FIRST_INSTALL.md) points to immutable-tag URLs for the **offline** 0.1.47 Setup EXE and both BINs. Existing apps read the stable signed v1 feed from latest. A patch-only feed uses the new target version, direct patches and `install: []`. Every asset URL is constructed from its own feed version; never place old installer names, foreign URLs or extra keys in a new v1 body.

**Retired for patch-only releases:** `releases/latest/download/SFX-Desk-Personal-Online-Setup.exe`. That URL can return 404; there is no redirect or replacement asset at that name. Use the [canonical Chinese first-install page](https://github.com/Zhaoshangqi/SFX-Desk-Personal/blob/main/docs/FIRST_INSTALL.md) in announcements and release notes, after the page is on main. The patch-only upload allowlist excludes **all** bootstraps.

The **shipped old online bootstrap** reads latest even if the EXE itself came from a tagged URL. In the 0.1.47 source (`d021ad5210979935c7780eb818ee069cdee349fb`), `online_setup.rs` checks `feed.install.first()` before staging. It cannot install from an empty array. Never copy it forward as a fallback-capable binary. A separately developed bootstrap can embed the recorded signed base envelope rather than fetch it; that binary needs independent provenance and native acceptance before any future decision to distribute it. No changes to the updater's `latest/download/sfx-distribution-v1.json` URL.

## Inputs

- Python 3.11+ with `cryptography`, PowerShell 7 for the release scripts, non-C work/temp/cache. Only the **public** stable Windows RSA blob is required for preflight. Its SHA-256 is pinned in the tool.
- Base and previous public release archives use the 0.1.47 layout: `public-feed/sfx-distribution-v1.json`, `public-receipt.json`, `verified-public-feed.json`, `release/SHA256SUMS.txt`, `native/{portable,bound}.exe`, and both native route QA arrays (`verified-registered.json`, `verified-bound.json`). Full bases also need the audited payload manifest and fresh-install receipt. For future patch-only archives keep equivalent provenance/QA records. The public-asset receipts use GitHub CLI's tagName/isDraft/url/assets format. The tool does not query GitHub or prove a snapshot is still latest.
- The production first-install base is pinned by version, signed-envelope digest and both native program hashes. Rotating it is a reviewed code/documentation change. Only `rehearse` accepts a historical base. Set the predecessor **explicitly**; planning includes both base and previous release, their supported sources, and both layouts. Missing, conflicting or duplicate hashes and more than 64 direct entries block preparation. No multi-hop assumptions.
- Build each planned route using `scripts/build-desktop-update.ps1` with verified Previous/Next snapshots and `-Work "$build/$from-$layout"`. The registered build is portable, the bound build is not. Use the established native patch QA against **isolated** fixtures for every route. The target build root needs `payload/package-manifest.json`, `native/{portable,bound}.exe`, both QA arrays, and each builder's original `entries.iss` and `output/{update-entry.json,<patch EXE>}`. Native QA is a required input, not something preflight performs.
- Supply a JSON object mapping **every source version** to its genuine registered `package-manifest.json` path. Relative paths resolve against this JSON file. Use published snapshots, not installed user directories. The tool compares inventories and ties exact manifest bytes to the Inno builder guards. Model/runtime changes outside the patchable files, missing files or additions require full-base review. This is manifest-level validation, not a rehash of every installed model. No installer BIN is copied or opened.

## Commands

From the source root, set the variables below to real paths. All output directories must be new, with an existing non-C parent, outside the input archives.

```powershell
$env:TEMP = $env:TMP = $env:TMPDIR = $work  # existing task-local non-C directory
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:XDG_CACHE_HOME = $env:PIP_CACHE_DIR = Join-Path $work 'cache'
$tool = 'scripts/patch_only_release.py'
$common = @('--base',$archive047,'--previous',$previousArchive,'--previous-version',$previousVersion,
            '--target',$targetVersion,'--public-key',$stablePublicBlob)
python -B $tool plan @common --out "$work/plan"
# Build/test every row in plan/preflight.json before continuing.
$inputs = @('--build-root',$build,'--manifests',$sourceManifestMap,'--notes',$plainTextNotes)
python -B $tool prepare @common @inputs --out "$work/prepared"
./scripts/sign-distribution.ps1 -PatchOnly -ValidateOnly -BodyFile "$work/prepared/distribution-body.json" `
    -Assets $build -Output "$work/sfx-distribution-v1.json"
```

`prepare` emits an **unsigned** body, immutable base links, release notes and a machine-readable report. It stream-hashes the actual patch EXEs in place, binds them to each source hash and the recorded QA target native hashes. It neither stages duplicate binaries nor fabricates a signature. Full-mode signer validation still requires 1..8 correctly ordered setup files; patch-only signing is explicit. Each artifact must be less than 2 GiB. Notes are limited to 16 KiB, the signed envelope to 128 KiB.

Only a separately authorized signing operator may sign the prepared body, using the same `-PatchOnly` parameters without `-ValidateOnly`. Do not pass a pre-existing full release directory to the patch-only signer. Once an actual signed candidate is available, re-run all checks from unchanged inputs:

```powershell
python -B $tool check-signed @common @inputs --signed-feed "$work/sfx-distribution-v1.json" --out "$work/checked"
```

Only `check-signed` emits `SHA256SUMS.txt` and the explicit `upload-files.json` allowlist (patch EXEs, signed feed, checksums). Do not glob the output or an archive. The base links belong in the release notes, **not** the patch asset inventory. The old full-release publish script's fixed 16 assets, fresh install and bootstrap assumptions do not apply. This tool does not publish. A release operator must independently check source/tag refs, previous latest, native acceptance and release state. Re-run `check-signed` with `--draft-receipt` or `--public-receipt` and a new output folder to check the exact recorded inventory, URLs, SHA-256s, sizes and release visibility. After publication, independently verify what latest serves with the shipped Windows verifier; a local receipt is not that test.

## Historical replay

`rehearse` takes the same base/previous/target/public-key and build-root/manifests arguments, plus `--base-version` and a new `--out`. Use 0.1.46 for both base and previous and genuine 0.1.47 for target/build-root. Notes come from the target's actual signed feed. This compares the prepared entries against all ten public signed patch entries and yields a **replay only**, never a signed patch-only release. Set `SFX_RELEASE_ARCHIVES` to the archive parent, then run `python -B -m unittest discover -s tests -p test_patch_only_release.py -v` for the local regression suite.

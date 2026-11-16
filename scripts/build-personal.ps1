[CmdletBinding()]
param([switch]$SkipWorker, [string]$CandidateName, [string]$DataRoot, [switch]$CleanPortable)

function Resolve-SfxConfiguredDataRoot {
    param([Parameter(Mandatory)][string]$DataRoot)
    if ($DataRoot -notmatch '^[a-zA-Z]:[\\/]' -and $DataRoot -notmatch '^\\\\[^\\]+\\[^\\]+(?:\\|$)') {
        throw 'Configured data root must be absolute'
    }
    $resolved = [IO.Path]::GetFullPath($DataRoot)
    $drivePath = $resolved -replace '^\\\\[.?]\\', ''
    if ([IO.Path]::GetPathRoot($drivePath) -ieq 'C:\') {
        throw 'Configured data root cannot use the C: drive'
    }
    if (-not (Test-Path -LiteralPath (Join-Path $resolved 'app.sqlite3') -PathType Leaf)) {
        throw "Configured data root requires an existing app.sqlite3: $resolved"
    }
    return $resolved
}

function Write-SfxDataLocation {
    param([Parameter(Mandatory)][string]$Destination, [Parameter(Mandatory)][string]$DataRoot)
    $resolved = Resolve-SfxConfiguredDataRoot -DataRoot $DataRoot
    $destinationPath = [IO.Path]::GetFullPath($Destination)
    if ([IO.Path]::GetPathRoot($destinationPath) -ine 'E:\') {
        throw 'Data-location sidecar writes must stay on E:'
    }
    $sidecar = Join-Path $destinationPath 'data-location.json'
    $payload = [ordered]@{version=1; dataRoot=$resolved} | ConvertTo-Json -Compress
    $bytes = [Text.UTF8Encoding]::new($false).GetBytes($payload)
    $stream = [IO.File]::Open($sidecar, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
    try {
        $stream.Write($bytes, 0, $bytes.Length)
        $stream.Flush($true)
    } finally { $stream.Dispose() }
}

$ErrorActionPreference = 'Stop'
if ($CleanPortable -and $PSBoundParameters.ContainsKey('DataRoot')) {
    throw 'Clean portable builds cannot bind a personal data root'
}
if ($CleanPortable -and -not $CandidateName) {
    throw 'Clean portable builds require a new CandidateName'
}
. (Join-Path $PSScriptRoot 'dev-env.ps1')
. (Join-Path $PSScriptRoot 'portable-destination.ps1')
$project = $env:SFX_DESK_PROJECT_ROOT
$destination = Resolve-SfxPortableDestination -Project $project -CandidateName $CandidateName
$configuredDataRoot = $null
if ($PSBoundParameters.ContainsKey('DataRoot')) {
    $configuredDataRoot = Resolve-SfxConfiguredDataRoot -DataRoot $DataRoot
    if (Test-Path -LiteralPath (Join-Path $destination 'data-location.json')) {
        throw 'Data-location binding already exists; choose a new CandidateName'
    }
}
$running = @(Get-Process -Name 'SFX Desk Personal', 'sfx-worker' -ErrorAction SilentlyContinue)
Assert-SfxPortableNotRunning -Destination $destination -Processes $running
Push-Location $project
try {
    if (-not $SkipWorker) {
        & '.\.venv\Scripts\python.exe' -m PyInstaller --noconfirm --onedir --console --noupx --name sfx-worker --distpath .cache\worker-dist --workpath .cache\worker-build --specpath .cache --paths src --collect-data sfx_model_kit --collect-binaries onnxruntime --collect-data onnxruntime --exclude-module torch --exclude-module matplotlib --exclude-module transformers --exclude-module tensorflow --exclude-module numba --exclude-module pandas --exclude-module pytest scripts\worker_entry.py
        if ($LASTEXITCODE -ne 0) { throw 'Worker build failed' }
    }
    Push-Location desktop
    try {
        & npm.cmd run build
        if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed' }
        $features = if ($CleanPortable) { 'custom-protocol,portable-distribution' } else { 'custom-protocol' }
        & cargo build --release --offline --features $features --manifest-path src-tauri\Cargo.toml
        if ($LASTEXITCODE -ne 0) { throw 'Desktop build failed' }
    } finally { Pop-Location }
    $destination = Resolve-SfxPortableDestination -Project $project -CandidateName $CandidateName
    $running = @(Get-Process -Name 'SFX Desk Personal', 'sfx-worker' -ErrorAction SilentlyContinue)
    Assert-SfxPortableNotRunning -Destination $destination -Processes $running
    $resources = Join-Path $destination 'resources'
    New-Item -ItemType Directory -Force -Path $resources | Out-Null
    Copy-Item -LiteralPath (Join-Path $project '.cache\cargo-target\release\sfx-desk-personal.exe') -Destination (Join-Path $destination 'SFX Desk Personal.exe') -Force
    $workerTarget = Join-Path $resources 'worker'
    New-Item -ItemType Directory -Force -Path $workerTarget | Out-Null
    Get-ChildItem -LiteralPath (Join-Path $project '.cache\worker-dist\sfx-worker') | Copy-Item -Destination $workerTarget -Recurse -Force
    $modelTarget = Join-Path $resources 'models'
    New-Item -ItemType Directory -Force -Path $modelTarget | Out-Null
    Get-ChildItem -LiteralPath (Join-Path $project 'models') | Copy-Item -Destination $modelTarget -Recurse -Force
    if ($CandidateName) {
        $previousPythonPath = $env:PYTHONPATH
        try {
            $env:PYTHONPATH = Join-Path $project 'src'
            & '.\.venv\Scripts\python.exe' scripts/seed_packaged_model_verification.py $destination
            if ($LASTEXITCODE -ne 0) { throw 'Packaged model verification failed' }
        } finally { $env:PYTHONPATH = $previousPythonPath }
    }
    Copy-Item -LiteralPath (Join-Path $project 'LICENSE_NOTES.md') -Destination $destination -Force
    if ($configuredDataRoot) {
        Write-SfxDataLocation -Destination $destination -DataRoot $configuredDataRoot
    }
    Get-FileHash -LiteralPath (Join-Path $destination 'SFX Desk Personal.exe') -Algorithm SHA256
} finally { Pop-Location }

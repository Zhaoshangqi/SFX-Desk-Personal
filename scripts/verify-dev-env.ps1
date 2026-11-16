[CmdletBinding()]
param()

. (Join-Path $PSScriptRoot 'dev-env.ps1')

$requiredPaths = [ordered]@{
    RUSTUP_HOME = $env:RUSTUP_HOME
    CARGO_HOME = $env:CARGO_HOME
    NPM_CONFIG_CACHE = $env:NPM_CONFIG_CACHE
    PIP_CACHE_DIR = $env:PIP_CACHE_DIR
    TEMP = $env:TEMP
    TMP = $env:TMP
    CARGO_TARGET_DIR = $env:CARGO_TARGET_DIR
}

foreach ($entry in $requiredPaths.GetEnumerator()) {
    $resolvedPath = [System.IO.Path]::GetFullPath($entry.Value)
    if ([System.IO.Path]::GetPathRoot($resolvedPath) -ine 'E:\') {
        throw "$($entry.Key) is not on E:: $resolvedPath"
    }
    if (-not (Test-Path -LiteralPath $resolvedPath -PathType Container)) {
        throw "$($entry.Key) directory is missing: $resolvedPath"
    }
}

$tools = @('rustup.exe', 'rustc.exe', 'cargo.exe')
$toolVersions = [ordered]@{}
foreach ($tool in $tools) {
    $expectedPath = Join-Path $env:CARGO_HOME "bin\$tool"
    if (-not (Test-Path -LiteralPath $expectedPath -PathType Leaf)) {
        throw "Missing E-drive Rust tool: $expectedPath"
    }
    $resolvedCommand = (Get-Command $tool -ErrorAction Stop).Source
    if (-not $resolvedCommand.StartsWith($env:CARGO_HOME, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "$tool resolved outside project CARGO_HOME: $resolvedCommand"
    }
    $toolVersions[$tool] = (& $expectedPath --version | Select-Object -First 1)
}

[pscustomobject]@{
    ProjectRoot = $env:SFX_DESK_PROJECT_ROOT
    Paths = $requiredPaths
    Tools = $toolVersions
} | ConvertTo-Json -Depth 4

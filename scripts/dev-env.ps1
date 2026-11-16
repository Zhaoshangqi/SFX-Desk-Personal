[CmdletBinding()]
param()

$projectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$projectDrive = [System.IO.Path]::GetPathRoot($projectRoot)

if ($projectDrive -ine 'E:\') {
    throw "SFX Desk development environment must stay on E:. Resolved project root: $projectRoot"
}

function Set-ProjectEnvironmentPath {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][string]$RelativePath
    )

    $resolvedPath = [System.IO.Path]::GetFullPath((Join-Path $projectRoot $RelativePath))
    if ([System.IO.Path]::GetPathRoot($resolvedPath) -ine 'E:\') {
        throw "$Name escaped the approved E: drive boundary: $resolvedPath"
    }

    New-Item -ItemType Directory -Force -Path $resolvedPath | Out-Null
    Set-Item -Path "Env:$Name" -Value $resolvedPath
    return $resolvedPath
}

$cargoHome = Set-ProjectEnvironmentPath -Name 'CARGO_HOME' -RelativePath '.toolchains\cargo'
Set-ProjectEnvironmentPath -Name 'RUSTUP_HOME' -RelativePath '.toolchains\rustup' | Out-Null
Set-ProjectEnvironmentPath -Name 'NPM_CONFIG_CACHE' -RelativePath '.cache\npm' | Out-Null
Set-ProjectEnvironmentPath -Name 'PIP_CACHE_DIR' -RelativePath '.cache\pip' | Out-Null
Set-ProjectEnvironmentPath -Name 'PYINSTALLER_CONFIG_DIR' -RelativePath '.cache\pyinstaller' | Out-Null
Set-ProjectEnvironmentPath -Name 'TEMP' -RelativePath '.cache\temp' | Out-Null
Set-ProjectEnvironmentPath -Name 'TMP' -RelativePath '.cache\temp' | Out-Null
Set-ProjectEnvironmentPath -Name 'CARGO_TARGET_DIR' -RelativePath '.cache\cargo-target' | Out-Null
Set-ProjectEnvironmentPath -Name 'PYTHONPYCACHEPREFIX' -RelativePath '.cache\python-bytecode' | Out-Null

$cargoBin = Join-Path $cargoHome 'bin'
$pathEntries = @($env:PATH -split ';' | Where-Object { $_ })
if ($pathEntries -notcontains $cargoBin) {
    $env:PATH = "$cargoBin;$env:PATH"
}

$env:SFX_DESK_PROJECT_ROOT = $projectRoot
$env:RUSTUP_INIT_SKIP_PATH_CHECK = 'yes'

Write-Verbose "SFX Desk E-drive development environment active at $projectRoot"

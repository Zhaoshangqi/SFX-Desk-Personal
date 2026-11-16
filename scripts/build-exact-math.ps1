$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'dev-env.ps1')
$project = $env:SFX_DESK_PROJECT_ROOT
$output = Join-Path $project '.cache/native-math'
New-Item -ItemType Directory -Path $output -Force | Out-Null
& rustc --edition=2021 --crate-type cdylib -C opt-level=3 -C panic=abort (Join-Path $project 'native/exact_math.rs') -o (Join-Path $output 'sfx_exact_math.dll')
if ($LASTEXITCODE -ne 0) { throw 'Exact math build failed' }

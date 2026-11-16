param([switch]$EmbeddedArchive)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'dev-env.ps1')
$project = $env:SFX_DESK_PROJECT_ROOT
& (Join-Path $PSScriptRoot 'build-exact-math.ps1')
$python = Join-Path $project '.venv-gpu/Scripts/python.exe'
if (-not $EmbeddedArchive) {
    Push-Location $project
    try {
        & $python -m PyInstaller --noconfirm --distpath .cache/gpu-worker-dist --workpath .cache/gpu-worker-external-build scripts/gpu-worker-external.spec
        if ($LASTEXITCODE -ne 0) { throw 'External-archive GPU worker build failed' }
    } finally { Pop-Location }
    return
}
$runtimeRoot = Join-Path $project '.venv-gpu/Lib/site-packages/nvidia'
if (-not (Test-Path -LiteralPath $runtimeRoot -PathType Container)) { throw 'Install isolated GPU dependencies first' }
$arguments = @('-m', 'PyInstaller', '--noconfirm', '--onedir', '--console', '--noupx', '--name', 'sfx-worker',
    '--distpath', '.cache/gpu-worker-dist', '--workpath', '.cache/gpu-worker-build', '--specpath', '.cache/gpu-worker-spec',
    '--paths', 'src', '--collect-data', 'sfx_model_kit', '--collect-binaries', 'onnxruntime', '--collect-data', 'onnxruntime',
    '--copy-metadata', 'onnxruntime-gpu', '--exclude-module', 'torch', '--exclude-module', 'matplotlib',
    '--hidden-import', 'usearch.index', '--hidden-import', 'usearch.compiled', '--copy-metadata', 'usearch',
    '--hidden-import', 'tqdm',
    '--exclude-module', 'transformers', '--exclude-module', 'tensorflow', '--exclude-module', 'numba',
    '--exclude-module', 'pandas', '--exclude-module', 'pytest')
$names = @{}
$arguments += @('--add-binary', "$(Join-Path $project '.cache/native-math/sfx_exact_math.dll');exact-math")
foreach ($file in Get-ChildItem -LiteralPath (Join-Path $project 'src/sfx_model_kit') -File | Where-Object { $_.Extension -in @('.sql', '.json') }) {
    $arguments += @('--add-data', "$($file.FullName);sfx_model_kit")
}
foreach ($file in Get-ChildItem -LiteralPath $runtimeRoot -Filter '*.dll' -File -Recurse) {
    if ($names.ContainsKey($file.Name)) { throw "Duplicate GPU DLL: $($file.Name)" }
    $names[$file.Name] = $true
    $arguments += @('--add-binary', "$($file.FullName);gpu-libs")
}
if (-not $names.ContainsKey('cudnn64_9.dll') -or -not $names.ContainsKey('cublas64_12.dll')) { throw 'Incomplete GPU DLL inventory' }
foreach ($file in Get-ChildItem -LiteralPath $runtimeRoot -File -Recurse | Where-Object { $_.Name -match '^(LICENSE|EULA)' }) {
    $relative = [IO.Path]::GetRelativePath($runtimeRoot, $file.DirectoryName)
    $arguments += @('--add-data', "$($file.FullName);gpu-licenses/$relative")
}
$arguments += 'scripts/worker_entry.py'
Push-Location $project
try {
    & $python @arguments
    if ($LASTEXITCODE -ne 0) { throw 'GPU worker build failed' }
} finally { Pop-Location }

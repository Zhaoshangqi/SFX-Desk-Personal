param([string]$Candidate = 'scan-release-20260929', [switch]$RequireClosed)

$ErrorActionPreference = 'Stop'
if ($Candidate -notmatch '^[a-zA-Z0-9-]+$') { throw 'Invalid candidate name' }
$appRoot = 'F:\SFX-Desk-Personal\app-library-controls-v31'
$source = (Resolve-Path (Join-Path $PSScriptRoot "../portable-candidates/$Candidate/resources/worker")).Path
$resources = Join-Path $appRoot 'resources'
$target = Join-Path $resources 'worker'
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$staged = Join-Path $resources "worker-staged-$stamp"
$backup = Join-Path $resources "worker-backup-$stamp"
foreach ($path in @($resources, $target, $source)) {
    if ((Get-Item -LiteralPath $path).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Unexpected reparse point: $path" }
}
if ((Test-Path -LiteralPath $staged) -or (Test-Path -LiteralPath $backup)) { throw 'Destination already exists' }
Copy-Item -LiteralPath $source -Destination $staged -Recurse
$files = @(Get-ChildItem -LiteralPath $source -Recurse -File)
foreach ($file in $files) {
    $relative = $file.FullName.Substring($source.Length + 1)
    $copied = Join-Path $staged $relative
    if ((Get-FileHash -LiteralPath $file.FullName).Hash -ne (Get-FileHash -LiteralPath $copied).Hash) { throw "Hash mismatch: $relative" }
}
$executable = Join-Path $appRoot 'SFX Desk Personal.exe'
$running = @(Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -eq $executable })
if ($RequireClosed -and $running.Count) { throw 'Please close the app normally before deployment; no window control attempted' }
foreach ($instance in $running) {
    $process = Get-Process -Id $instance.ProcessId
    if (-not $process.CloseMainWindow()) { throw 'Normal window close was not accepted; not replacing' }
    if (-not $process.WaitForExit(45000)) { throw 'App has not exited normally; not replacing' }
}
$deadline = (Get-Date).AddSeconds(30)
do {
    $children = @(Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -like "$appRoot\*" })
    if (-not $children.Count) { break }
    Start-Sleep -Milliseconds 300
} while ((Get-Date) -lt $deadline)
if ($children.Count) { throw 'Owned processes remain; not replacing' }
$dataBackup = "F:\SFX-Desk-Personal\backups\scan-worker-$stamp"
New-Item -ItemType Directory -Path $dataBackup | Out-Null
foreach ($name in @('app.sqlite3','app.sqlite3-wal','app.sqlite3-shm')) {
    $path = Join-Path 'F:\SFX-Desk-Personal\data' $name
    if (Test-Path -LiteralPath $path) { Copy-Item -LiteralPath $path -Destination (Join-Path $dataBackup $name) }
}
if ([IO.Path]::GetFullPath($target) -ne "$appRoot\resources\worker") { throw 'Target boundary mismatch' }
foreach ($movePath in @($target, $staged, $backup)) {
    if ([IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($movePath)) -ne [IO.Path]::GetFullPath($resources)) { throw 'Move boundary mismatch' }
}
Move-Item -LiteralPath $target -Destination $backup
try { Move-Item -LiteralPath $staged -Destination $target }
catch {
    Move-Item -LiteralPath $backup -Destination $target
    throw
}
$receipt = @{date=(Get-Date).ToString('o'); candidate=$Candidate; workerBackup=$backup; databaseBackup=$dataBackup; files=$files.Count; pkgSha256=(Get-FileHash -LiteralPath (Join-Path $target 'sfx-worker.pkg')).Hash}
$receipt | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $appRoot 'scan-worker-release-20260929.json') -Encoding UTF8
Start-Process -FilePath $executable -WorkingDirectory $appRoot -WindowStyle Hidden
$receipt | ConvertTo-Json

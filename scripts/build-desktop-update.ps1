param(
    [Parameter(Mandatory)][string]$Previous,
    [Parameter(Mandatory)][string]$Next,
    [Parameter(Mandatory)][string]$FromVersion,
    [Parameter(Mandatory)][string]$ToVersion,
    [Parameter(Mandatory)][ValidateSet('registered','bound')][string]$Layout,
    [Parameter(Mandatory)][string]$Compiler,
    [Parameter(Mandatory)][string]$Work
)
$ErrorActionPreference = 'Stop'
$template = Join-Path $PSScriptRoot 'desktop-update.iss'
$app = 'SFX Desk Personal.exe'
foreach ($version in $FromVersion,$ToVersion) {
    if ($version -notmatch '^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$') { throw 'Invalid release version' }
}
if ([version]$FromVersion -ge [version]$ToVersion) { throw 'Updates must increase the version' }
$Previous = (Resolve-Path -LiteralPath $Previous).Path
$Next = (Resolve-Path -LiteralPath $Next).Path
$Work = [IO.Path]::GetFullPath($Work)
if ($Work -notmatch '^[D-Zd-z]:\\' -or (Test-Path -LiteralPath $Work) -or
    $Work.StartsWith($Previous + '\', 'OrdinalIgnoreCase') -or $Work.StartsWith($Next + '\', 'OrdinalIgnoreCase')) {
    throw 'Use a new, independent, non-C drive working directory'
}
function Ordinary([string]$Path) {
    $item = Get-Item -Force -LiteralPath $Path
    while ($item) {
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Redirected path: $item" }
        $item = if ($item -is [IO.FileInfo]) { $item.Directory } else { $item.Parent }
    }
}
function Hash([string]$Path) {
    Ordinary $Path
    (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}
Ordinary (Split-Path -Parent $Work)
$previousExe = Join-Path $Previous $app
$nextExe = Join-Path $Next $app
if ([Diagnostics.FileVersionInfo]::GetVersionInfo($previousExe).ProductVersion -ne $FromVersion -or
    [Diagnostics.FileVersionInfo]::GetVersionInfo($nextExe).ProductVersion -ne $ToVersion) {
    throw 'Installer versions do not match their program files'
}
$staging = Join-Path $Work 'staging'
$output = Join-Path $Work 'output'
[void](New-Item -ItemType Directory -Path $staging,$output,(Join-Path $Work 'tmp'))
$env:TEMP = Join-Path $Work 'tmp'
$env:TMP = $env:TEMP
$check = [Collections.Generic.List[string]]::new()
$change = [Collections.Generic.List[string]]::new()
$paths = @($app, 'resources\worker\sfx-worker.exe', 'resources\worker\sfx-worker.pkg', 'resources\worker\_internal\base_library.zip')
if ($Layout -eq 'registered') { $paths += @('START-HERE.md', 'package-manifest.json') }
foreach ($path in $paths) {
    $old = Hash (Join-Path $Previous $path)
    $new = Hash (Join-Path $Next $path)
    $check.Add("  AddCheck('$path', '$old', '$new');")
    if ($old -eq $new) {
        if ($path -eq $app) { throw 'Program payload remains unchanged' }
        continue
    }
    $destination = Join-Path $staging $path
    [void](New-Item -ItemType Directory -Path (Split-Path -Parent $destination) -Force)
    Copy-Item -LiteralPath (Join-Path $Next $path) -Destination $destination
    if ((Hash $destination) -ne $new) { throw 'Could not stage verified file' }
    $change.Add("  AddChange('$path', '$old', '$new');")
}
$runtimeAnchors = @('resources\models\manifest.json')
if ($Layout -eq 'registered') { $runtimeAnchors += 'resources\webview2\msedgewebview2.exe' }
foreach ($path in $runtimeAnchors) {
    $old = Hash (Join-Path $Previous $path)
    if ((Hash (Join-Path $Next $path)) -ne $old) { throw "A runtime change requires an installer rather than this patch: $path" }
    $check.Add("  AddCheck('$path', '$old', '$old');")
}
@('procedure InitEntries;', 'begin') + $check.ToArray() + $change.ToArray() + @('end;') |
    Set-Content -LiteralPath (Join-Path $Work 'entries.iss') -Encoding utf8BOM
"SFX Desk Personal $FromVersion → $ToVersion" | Set-Content -LiteralPath (Join-Path $Work 'update-info.txt') -Encoding utf8BOM
$switches = @("/DRoot=$Work","/DOutput=$output","/DFromVersion=$FromVersion","/DToVersion=$ToVersion")
$suffix = ''
if ($Layout -eq 'bound') { $switches += '/DBoundInstall=1'; $suffix = '-bound' }
& $Compiler /Q @switches $template
if ($LASTEXITCODE -ne 0) { throw 'Inno Setup compilation failed' }
$file = Get-Item -LiteralPath (Join-Path $output "SFX-Desk-Personal-$FromVersion-to-$ToVersion-Update$suffix-win-x64.exe")
[ordered]@{from=$FromVersion;layout=$Layout;program_sha256=(Hash $previousExe);
    asset=[ordered]@{name=$file.Name;bytes=$file.Length;sha256=(Hash $file.FullName)}} |
    ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $output 'update-entry.json') -Encoding utf8
$file.FullName

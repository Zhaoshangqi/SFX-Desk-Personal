function Resolve-SfxPortableDestination {
    param([Parameter(Mandatory)][string]$Project, [string]$CandidateName)
    $projectPath = [IO.Path]::GetFullPath($Project)
    if ([IO.Path]::GetPathRoot($projectPath) -ne 'E:\') { throw 'Portable builds must stay on E:' }
    if ($CandidateName) {
        if ($CandidateName -notmatch '^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$' -or $CandidateName -match '^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])$') {
            throw 'Invalid candidate name'
        }
        $candidateRoot = Join-Path $projectPath (Join-Path 'portable-candidates' $CandidateName)
        if (Test-Path -LiteralPath $candidateRoot) { throw 'Candidate already exists; choose a new name' }
        $destination = Join-Path $candidateRoot 'SFX Desk Personal'
    } else {
        $destination = Join-Path $projectPath 'portable\SFX Desk Personal'
    }
    $ancestor = $destination
    while ($ancestor) {
        if (Test-Path -LiteralPath $ancestor) {
            $item = Get-Item -LiteralPath $ancestor -Force -ErrorAction Stop
            if (-not $item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                throw 'Portable destination ancestors must be ordinary directories'
            }
        }
        $ancestor = [IO.Path]::GetDirectoryName($ancestor)
    }
    return $destination
}

function Assert-SfxPortableNotRunning {
    param([Parameter(Mandatory)][string]$Destination, [object[]]$Processes = @())
    $prefix = [IO.Path]::GetFullPath($Destination).TrimEnd('\') + '\'
    foreach ($processInfo in $Processes) {
        if (-not $processInfo.Path) { throw 'Cannot verify a running app path; refusing to overwrite' }
        if ([IO.Path]::GetFullPath($processInfo.Path).StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) {
            throw 'Target package is running; use a new CandidateName and leave it untouched'
        }
    }
}

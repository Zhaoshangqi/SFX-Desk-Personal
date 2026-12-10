param(
    [Parameter(Mandatory)][string]$BodyFile,
    [Parameter(Mandatory)][string]$Assets,
    [Parameter(Mandatory)][string]$Output,
    [switch]$PatchOnly,
    [switch]$ValidateOnly
)
$ErrorActionPreference = 'Stop'
$Output = [IO.Path]::GetFullPath($Output)
if ($Output -notmatch '^[D-Zd-z]:\\' -or (Test-Path -LiteralPath $Output)) {
    throw 'Use a new output path on a non-C drive'
}
$body = Get-Content -LiteralPath $BodyFile -Raw -Encoding utf8
$manifest = $body | ConvertFrom-Json
if ($manifest.schema -ne 1 -or $manifest.version -notmatch '^\d+\.\d+\.\d+$') { throw 'Invalid distribution schema' }
if ($manifest.install -isnot [array] -or $manifest.update -isnot [array] -or $manifest.update.Count -gt 64) {
    throw 'Invalid distribution arrays'
}
$parts = @($manifest.install)
if ($PatchOnly) {
    if ($parts.Count -ne 0 -or $manifest.update.Count -eq 0) { throw 'Patch-only requires routes and install: []' }
} elseif ($parts.Count -eq 0 -or $parts.Count -gt 8) { throw 'A full release must include 1..8 installer assets' }
$index = 0
foreach ($part in $parts) {
    $ending = if ($index -eq 0) { '.exe' } else { "-$index.bin" }
    if ($part.name -cne ("SFX-Desk-Personal-$($manifest.version)-win-x64-Setup" + $ending)) { throw 'Invalid setup part name' }
    $index++
}
$routes = @{}
foreach ($entry in @($manifest.update)) {
    if ($entry.from -notmatch '^\d+\.\d+\.\d+$' -or [version]$entry.from -ge [version]$manifest.version -or
        $entry.layout -cnotin @('bound','registered') -or $entry.program_sha256 -cnotmatch '^[0-9a-f]{64}$') { throw 'Invalid update entry' }
    $suffix = if ($entry.layout -eq 'bound') { '-bound' } else { '' }
    if ($entry.asset.name -cne "SFX-Desk-Personal-$($entry.from)-to-$($manifest.version)-Update$suffix-win-x64.exe") { throw 'Wrong update asset name' }
    if ($routes.ContainsKey($entry.asset.name)) { throw 'Duplicate patch route' }
    $routes.Add($entry.asset.name, "$($entry.from)-$($entry.layout)")
    $parts += $entry.asset
}
foreach ($part in $parts) {
    $folder = if ($PatchOnly) { Join-Path (Join-Path $Assets $routes[$part.name]) 'output' } else { $Assets }
    $path = Join-Path $folder $part.name
    $file = Get-Item -LiteralPath $path
    if ($file.Length -ne $part.bytes -or $file.Length -le 0 -or $file.Length -ge 2GB -or
        (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $part.sha256) {
        throw "Asset bytes do not match the proposed catalog: $($part.name)"
    }
}
if ($ValidateOnly) { return 'Validated distribution inputs (no signing)' }
if (-not ($env:SFX_DISTRIBUTION_PROTECTED_KEY_PATH -or $env:SFX_DISTRIBUTION_PRIVATE_KEY_PATH)) {
    throw 'Set the signing key path in the signing environment'
}
$rsa = [Security.Cryptography.RSA]::Create()
try {
    if ($env:SFX_DISTRIBUTION_PROTECTED_KEY_PATH) {
        Add-Type -AssemblyName System.Security.Cryptography.ProtectedData
        $entropy = [Text.Encoding]::UTF8.GetBytes('SFX Desk stable distribution signing v1')
        $plain = [Security.Cryptography.ProtectedData]::Unprotect(
            [IO.File]::ReadAllBytes($env:SFX_DISTRIBUTION_PROTECTED_KEY_PATH), $entropy,
            [Security.Cryptography.DataProtectionScope]::CurrentUser)
        try { $rsa.FromXmlString([Text.Encoding]::UTF8.GetString($plain)) }
        finally { [Array]::Clear($plain,0,$plain.Length) }
    } else {
        $rsa.FromXmlString([IO.File]::ReadAllText($env:SFX_DISTRIBUTION_PRIVATE_KEY_PATH))
    }
    if ($rsa.KeySize -lt 3072) { throw 'Use an RSA key of at least 3072 bits' }
    $signature = $rsa.SignData([Text.Encoding]::UTF8.GetBytes($body), [Security.Cryptography.HashAlgorithmName]::SHA256,
        [Security.Cryptography.RSASignaturePadding]::Pkcs1)
    $public = $rsa.ExportParameters($false)
    $blob = [IO.MemoryStream]::new()
    $writer = [IO.BinaryWriter]::new($blob)
    try {
        foreach ($number in @(0x31415352, $rsa.KeySize, $public.Exponent.Length, $public.Modulus.Length, 0, 0)) {
            $writer.Write([uint32]$number)
        }
        $writer.Write($public.Exponent)
        $writer.Write($public.Modulus)
        $envelope = [ordered]@{body=$body;signature=[Convert]::ToHexString($signature).ToLowerInvariant()} | ConvertTo-Json -Compress
        if ([Text.Encoding]::UTF8.GetByteCount($envelope) -gt 128KB) { throw 'Signed catalog exceeds the client size limit' }
        $envelope | Set-Content -LiteralPath $Output -Encoding utf8 -NoNewline
        [Convert]::ToHexString($blob.ToArray()).ToLowerInvariant()
    } finally { $writer.Dispose() }
} finally { $rsa.Dispose() }

[CmdletBinding()]
param()

. (Join-Path $PSScriptRoot 'dev-env.ps1')

$downloadDirectory = Join-Path $env:SFX_DESK_PROJECT_ROOT '.cache\rust-download'
$installerPath = Join-Path $downloadDirectory 'rustup-init.exe'
$installerUrl = 'https://static.rust-lang.org/rustup/dist/x86_64-pc-windows-msvc/rustup-init.exe'

New-Item -ItemType Directory -Force -Path $downloadDirectory | Out-Null

if (-not (Test-Path -LiteralPath $installerPath -PathType Leaf)) {
    Invoke-WebRequest -UseBasicParsing -Uri $installerUrl -OutFile $installerPath
}

& $installerPath -y --no-modify-path --profile minimal --default-host x86_64-pc-windows-msvc --default-toolchain stable
if ($LASTEXITCODE -ne 0) {
    throw "rustup-init failed with exit code $LASTEXITCODE"
}

$rustup = Join-Path $env:CARGO_HOME 'bin\rustup.exe'
& $rustup component add clippy rustfmt
if ($LASTEXITCODE -ne 0) {
    throw "rustup component installation failed with exit code $LASTEXITCODE"
}

& (Join-Path $env:CARGO_HOME 'bin\rustc.exe') --version
& (Join-Path $env:CARGO_HOME 'bin\cargo.exe') --version
& $rustup show active-toolchain

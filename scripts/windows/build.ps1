param(
    [switch]$Installer,
    [ValidateSet('writing', 'full')][string]$Edition = 'writing',
    [string]$Destination
)
$ErrorActionPreference = 'Stop'
$Root = Resolve-Path (Join-Path $PSScriptRoot '..\..')
Set-Location $Root
if (!$Destination) {
    $Destination = Join-Path $Root ("build\windows-$Edition-" + (Get-Date -Format 'yyyyMMdd-HHmmss'))
}
$buildArgs = @('scripts/windows/build_desktop.py', $Destination, '--edition', $Edition)
if ($Installer) {
    $compiler = Get-Command ISCC.exe -ErrorAction Stop
    $buildArgs += @('--iscc', $compiler.Source)
}
& python @buildArgs
if ($LASTEXITCODE) { exit $LASTEXITCODE }
Write-Host "Electron $Edition downloads: $Destination"

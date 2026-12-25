param(
    [switch]$Installer
)

$ErrorActionPreference = "Stop"

$Root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Set-Location $Root

Write-Host "==> Installing Node dependencies"
npm ci
npm ci --prefix frontend

Write-Host "==> Building frontend"
npm run build

Write-Host "==> Syncing Python dependencies"
Push-Location backend
uv sync --extra packaging --extra simulation

Write-Host "==> Building FateLoom.exe"
uv run --no-sync pyinstaller --clean --noconfirm fateloom-desktop.spec
Pop-Location

if ($Installer) {
    $ISCC = Get-Command iscc.exe -ErrorAction SilentlyContinue
    if (-not $ISCC) {
        throw "Inno Setup is not installed or iscc.exe is not on PATH. Install it from https://jrsoftware.org/isinfo.php"
    }

    Write-Host "==> Building Windows installer"
    & $ISCC.Source (Join-Path $Root "installer\windows\fateloom.iss")
}

Write-Host "==> Done"
Write-Host "EXE: backend\dist\FateLoom.exe"
if ($Installer) {
    Write-Host "Installer: installer\windows\Output\FateLoom-Setup.exe"
}

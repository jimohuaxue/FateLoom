# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules


ROOT = Path(SPECPATH).parent.parent
BACKEND = ROOT / "backend"
BACKEND_SCRIPTS = BACKEND / "scripts"
FRONTEND_DIST = ROOT / "frontend" / "dist"
LOCALES = ROOT / "locales"
ICON = ROOT / "frontend" / "public" / "favicon.ico"

datas = [
    (str(LOCALES), "locales"),
    (str(BACKEND_SCRIPTS), "backend/scripts"),
]

if FRONTEND_DIST.exists():
    datas.append((str(FRONTEND_DIST), "frontend/dist"))

hiddenimports = []
for package in ("camel", "camel_oasis", "openai", "pydantic", "fitz"):
    try:
        hiddenimports += collect_submodules(package)
    except Exception:
        pass

for package in ("camel", "camel_oasis"):
    try:
        datas += collect_data_files(package)
    except Exception:
        pass


a = Analysis(
    [str(BACKEND / "desktop.py")],
    pathex=[str(BACKEND)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="FateLoom",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ICON) if ICON.exists() else None,
)

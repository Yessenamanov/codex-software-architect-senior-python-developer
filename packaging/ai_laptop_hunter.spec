# -*- mode: python ; coding: utf-8 -*-

import os
import sys
from pathlib import Path


PROJECT_ROOT = Path(SPECPATH).resolve().parent
PACKAGE_DESTINATION = "ai_laptop_hunter"

# PyInstaller resolves native imports against PATH. Build agents may expose unrelated
# DLL toolchains there (for example Poppler's incompatible generic ICU DLL names), so
# limit discovery to Windows and the active Python environment.
_system_root = Path(os.environ["SystemRoot"])
_native_search_paths = (
    Path(sys.prefix),
    Path(sys.prefix) / "Scripts",
    Path(sys.base_prefix),
    Path(sys.base_prefix) / "DLLs",
    _system_root,
    _system_root / "System32",
)
os.environ["PATH"] = os.pathsep.join(
    str(path) for path in dict.fromkeys(_native_search_paths) if path.is_dir()
)

datas = [
    (str(PROJECT_ROOT / "config" / "default.toml"), f"{PACKAGE_DESTINATION}/_bundled"),
    (str(PROJECT_ROOT / "resources" / "seed_deals.json"), f"{PACKAGE_DESTINATION}/_bundled"),
    (
        str(PROJECT_ROOT / "resources" / "knowledge_base.json"),
        f"{PACKAGE_DESTINATION}/_bundled",
    ),
]
datas.extend(
    (
        str(migration),
        f"{PACKAGE_DESTINATION}/infrastructure/migrations",
    )
    for migration in sorted(
        (PROJECT_ROOT / "src" / PACKAGE_DESTINATION / "infrastructure" / "migrations").glob(
            "*.sql"
        )
    )
)

analysis = Analysis(
    [str(PROJECT_ROOT / "src" / PACKAGE_DESTINATION / "presentation" / "main.py")],
    pathex=[str(PROJECT_ROOT / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["paddleocr", "paddle", "playwright", "keyring", "httpx"],
    noarchive=False,
    optimize=1,
)
pyz = PYZ(analysis.pure)

executable = EXE(
    pyz,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="AI Laptop Hunter",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    contents_directory="_internal",
)
distribution = COLLECT(
    executable,
    analysis.binaries,
    analysis.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="AI Laptop Hunter",
)

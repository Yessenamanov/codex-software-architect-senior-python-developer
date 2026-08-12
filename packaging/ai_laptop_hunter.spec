# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path


PROJECT_ROOT = Path(SPECPATH).resolve().parent.parent
PACKAGE_DESTINATION = "ai_laptop_hunter"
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

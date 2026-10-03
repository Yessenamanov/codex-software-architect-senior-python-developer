# -*- mode: python ; coding: utf-8 -*-

import json
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, copy_metadata
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
)


PROJECT_ROOT = Path(SPECPATH).resolve().parent
PACKAGE_DESTINATION = "ai_laptop_hunter"

# Paddle probes and creates per-user cache directories while PyInstaller discovers
# dynamic submodules. Keep those build-time writes inside the disposable build tree.
_ocr_build_home = PROJECT_ROOT / "build" / "pyinstaller-ocr-home"
_ocr_build_cache = _ocr_build_home / ".cache"
_ocr_build_paddlex = _ocr_build_home / ".paddlex"
for _directory in (_ocr_build_home, _ocr_build_cache, _ocr_build_paddlex):
    _directory.mkdir(parents=True, exist_ok=True)
os.environ["HOME"] = str(_ocr_build_home)
os.environ["USERPROFILE"] = str(_ocr_build_home)
os.environ["XDG_CACHE_HOME"] = str(_ocr_build_cache)
os.environ["PADDLE_PDX_CACHE_HOME"] = str(_ocr_build_paddlex)

# PyInstaller resolves native imports against PATH. Build agents may expose unrelated
# DLL toolchains there, so limit discovery to Windows and the active Python environment.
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

build_manifest = PROJECT_ROOT / "build" / "build_manifest.json"
if not build_manifest.is_file():
    raise FileNotFoundError(f"Required build identity manifest is missing: {build_manifest}")
app_version = json.loads(build_manifest.read_text(encoding="utf-8"))["app_version"]
version_parts = tuple(int(part) for part in app_version.split(".")) + (0,)
version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=version_parts, prodvers=version_parts, fileType=1),
    kids=[
        StringFileInfo([
            StringTable("040904B0", [
                StringStruct("FileDescription", "Cookie Fresh"),
                StringStruct("FileVersion", app_version),
                StringStruct("InternalName", "Cookie Fresh"),
                StringStruct("OriginalFilename", "Cookie Fresh.exe"),
                StringStruct("ProductName", "Cookie Fresh"),
                StringStruct("ProductVersion", app_version),
            ]),
        ]),
        VarFileInfo([VarStruct("Translation", [1033, 1200])]),
    ],
)

datas = [
    (str(PROJECT_ROOT / "config" / "default.toml"), f"{PACKAGE_DESTINATION}/_bundled"),
    (str(PROJECT_ROOT / "resources" / "seed_deals.json"), f"{PACKAGE_DESTINATION}/_bundled"),
    (
        str(PROJECT_ROOT / "resources" / "knowledge_base.json"),
        f"{PACKAGE_DESTINATION}/_bundled",
    ),
    (str(PROJECT_ROOT / "resources" / "hardware_catalog.v1.json"), f"{PACKAGE_DESTINATION}/_bundled"),
    (str(PROJECT_ROOT / "resources" / "deal_policy.v1.json"), f"{PACKAGE_DESTINATION}/_bundled"),
    (
        str(PROJECT_ROOT / "resources" / "icons" / "app_icon.png"),
        f"{PACKAGE_DESTINATION}/_bundled",
    ),
    (
        str(PROJECT_ROOT / "resources" / "fonts" / "Inter-Variable.ttf"),
        f"{PACKAGE_DESTINATION}/_bundled",
    ),
    (
        str(PROJECT_ROOT / "resources" / "fonts" / "OFL.txt"),
        f"{PACKAGE_DESTINATION}/_bundled",
    ),
    (str(build_manifest), f"{PACKAGE_DESTINATION}/_bundled"),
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

ocr_model_root = PROJECT_ROOT / "data" / "ocr-runtime" / "paddlex" / "official_models"
for model_name in ("PP-OCRv6_medium_det", "PP-OCRv6_medium_rec"):
    model_directory = ocr_model_root / model_name
    if not model_directory.is_dir():
        raise FileNotFoundError(f"Required OCR model is missing: {model_directory}")
    datas.append(
        (
            str(model_directory),
            f"{PACKAGE_DESTINATION}/_bundled/ocr-models/{model_name}",
        )
    )

ocr_datas = []
ocr_binaries = []
# Paddle's wheel also ships development-only headers and import libraries. PyInstaller's
# Paddle hook plus collect_dynamic_libs include the executable modules and DLLs required by
# OCR; only PaddleOCR/PaddleX need packaged data and metadata here.
for distribution_name in ("paddleocr", "paddlex"):
    ocr_datas.extend(collect_data_files(distribution_name))
ocr_datas.extend(copy_metadata("paddlex", recursive=True))
for dependency_name in (
    "imagesize",
    "opencv-contrib-python",
    "pyclipper",
    "pypdfium2",
    "python-bidi",
    "shapely",
):
    ocr_datas.extend(copy_metadata(dependency_name))
ocr_binaries.extend(collect_dynamic_libs("paddle"))
datas.extend(ocr_datas)

analysis = Analysis(
    [str(PROJECT_ROOT / "src" / PACKAGE_DESTINATION / "presentation" / "main.py")],
    pathex=[str(PROJECT_ROOT / "src")],
    binaries=ocr_binaries,
    datas=datas,
    hiddenimports=[
        "httpx",
        "keyring",
        "keyring.backends.Windows",
        "paddleocr",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["playwright"],
    noarchive=False,
    optimize=1,
)
pyz = PYZ(analysis.pure)

executable = EXE(
    pyz,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="Cookie Fresh",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(PROJECT_ROOT / "resources" / "icons" / "app_icon.ico"),
    version=version_info,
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
    name="Cookie Fresh",
)

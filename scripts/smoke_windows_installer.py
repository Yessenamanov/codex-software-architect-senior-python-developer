"""Exercise a Windows installer without touching the user's application data."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from check_distribution import distribution_errors
from smoke_packaged_ocr import main as smoke_ocr
from smoke_windows_distribution import main as smoke_distribution


def main(arguments: list[str] | None = None) -> int:
    values = sys.argv[1:] if arguments is None else arguments
    if len(values) != 2:
        print("Usage: smoke_windows_installer.py <installer> <work-root>")
        return 2

    installer = Path(values[0]).resolve()
    if not installer.is_file():
        print(f"Missing installer: {installer}")
        return 2

    work_root = Path(values[1]).resolve() / f"installer-smoke-{uuid4().hex}"
    install_directory = work_root / "installed"
    install_log = work_root / "install.log"
    work_root.mkdir(parents=True)

    _run_hidden(
        installer,
        "/VERYSILENT",
        "/SUPPRESSMSGBOXES",
        "/NORESTART",
        "/NOCANCEL",
        "/NOICONS",
        "/SP-",
        f"/DIR={install_directory}",
        f"/LOG={install_log}",
    )

    errors = distribution_errors(install_directory)
    if errors:
        raise RuntimeError(f"Installed distribution is invalid: {'; '.join(errors)}")

    # Keep the imported-database temporary path below legacy MAX_PATH. Nesting
    # it under the installer work root can exceed 260 characters on Windows,
    # while a real LocalAppData installation uses a much shorter path.
    runtime_root = Path(values[1]).resolve() / "r"
    if smoke_distribution([str(install_directory), str(runtime_root)]) != 0:
        raise RuntimeError("Installed application smoke test failed")
    ocr_runtime_root = Path(values[1]).resolve() / "o"
    if smoke_ocr([str(install_directory), str(ocr_runtime_root)]) != 0:
        raise RuntimeError("Installed OCR smoke test failed")
    databases = tuple(runtime_root.rglob("ai_laptop_hunter.sqlite3"))
    if not databases:
        raise RuntimeError("Installed application did not create isolated user data")

    uninstaller = install_directory / "unins000.exe"
    if not uninstaller.is_file():
        raise RuntimeError("Installer did not create an uninstaller")
    extension_manifest = install_directory / "chrome-extension" / "manifest.json"
    if not extension_manifest.is_file():
        raise RuntimeError("Installer did not include the Chrome extension")
    _run_hidden(
        uninstaller,
        "/VERYSILENT",
        "/SUPPRESSMSGBOXES",
        "/NORESTART",
    )

    if (install_directory / "AI Laptop Hunter.exe").exists():
        raise RuntimeError("Uninstaller left the application executable behind")
    if extension_manifest.exists():
        raise RuntimeError("Uninstaller left the Chrome extension behind")
    if not all(database.is_file() for database in databases):
        raise RuntimeError("Uninstaller removed isolated application data")

    print(f"Windows installer lifecycle smoke test passed: {work_root}")
    return 0


def _run_hidden(executable: Path, *arguments: str) -> None:
    result = subprocess.run(  # noqa: S603 - fixed verified executable, no shell
        [str(executable), *arguments],
        check=False,
        creationflags=subprocess.CREATE_NO_WINDOW,
        timeout=180,
    )
    if result.returncode != 0:
        raise RuntimeError(f"{executable.name} exited with code {result.returncode}")


if __name__ == "__main__":
    raise SystemExit(main())

"""Exercise a Windows installer without touching the user's application data."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

from check_distribution import distribution_errors
from smoke_packaged_ocr import main as smoke_ocr
from smoke_windows_distribution import _verify_build_info
from smoke_windows_distribution import main as smoke_distribution


def main(arguments: list[str] | None = None) -> int:
    values = sys.argv[1:] if arguments is None else arguments
    if len(values) != 4:
        print(
            "Usage: smoke_windows_installer.py "
            "<installer> <work-root> <expected-git-sha> <expected-version>"
        )
        return 2

    installer = Path(values[0]).resolve()
    expected_git_sha = values[2]
    expected_version = values[3]
    if not installer.is_file():
        print(f"Missing installer: {installer}")
        return 2

    work_root = Path(values[1]).resolve() / f"installer-smoke-{uuid4().hex}"
    install_directory = work_root / "installed"
    install_log = work_root / "install.log"
    upgrade_log = work_root / "upgrade.log"
    uninstall_log = work_root / "uninstall.log"
    work_root.mkdir(parents=True)

    _install(installer, install_directory, install_log)

    errors = distribution_errors(install_directory)
    if errors:
        raise RuntimeError(f"Installed distribution is invalid: {'; '.join(errors)}")
    installed_executable = install_directory / "AI Laptop Hunter.exe"
    _verify_build_info(
        installed_executable,
        work_root / "installed-build-info.json",
        expected_git_sha,
        expected_version,
    )

    runtime_root = Path(values[1]).resolve() / "r"
    if (
        smoke_distribution(
            [
                str(install_directory),
                str(runtime_root),
                expected_git_sha,
                expected_version,
            ]
        )
        != 0
    ):
        raise RuntimeError("Installed application smoke test failed")
    ocr_runtime_root = Path(values[1]).resolve() / "o"
    if smoke_ocr([str(install_directory), str(ocr_runtime_root)]) != 0:
        raise RuntimeError("Installed OCR smoke test failed")
    databases = tuple(runtime_root.rglob("ai_laptop_hunter.sqlite3"))
    if not databases:
        raise RuntimeError("Installed application did not create isolated user data")
    database = databases[0]

    _write_upgrade_marker(database)
    stale_binary = install_directory / "_internal" / "installer-upgrade-stale.txt"
    stale_binary.write_text("must be removed by the upgrade", encoding="utf-8")

    _install(installer, install_directory, upgrade_log)
    errors = distribution_errors(install_directory)
    if errors:
        raise RuntimeError(f"Upgraded distribution is invalid: {'; '.join(errors)}")
    if stale_binary.exists():
        raise RuntimeError("Upgrade left a stale file in the installed runtime")
    _verify_build_info(
        installed_executable,
        work_root / "upgraded-build-info.json",
        expected_git_sha,
        expected_version,
    )
    _run_upgraded_application(install_directory, database, work_root)
    _verify_upgrade_marker(database)

    uninstaller = install_directory / "unins000.exe"
    if not uninstaller.is_file():
        raise RuntimeError("Installer did not create an uninstaller")
    extension_manifest = install_directory / "chrome-extension" / "manifest.json"
    if not extension_manifest.is_file():
        raise RuntimeError("Installer did not include the Chrome extension")
    _run_with_inno_log(
        uninstaller,
        uninstall_log,
        "/VERYSILENT",
        "/SUPPRESSMSGBOXES",
        "/NORESTART",
        f"/LOG={uninstall_log}",
    )

    if installed_executable.exists():
        raise RuntimeError("Uninstaller left the application executable behind")
    if extension_manifest.exists():
        raise RuntimeError("Uninstaller left the Chrome extension behind")
    if not all(database.is_file() for database in databases):
        raise RuntimeError("Uninstaller removed isolated application data")
    _verify_upgrade_marker(database)

    print(f"Windows installer lifecycle smoke test passed: {work_root}")
    return 0


def _install(installer: Path, install_directory: Path, log_path: Path) -> None:
    _run_with_inno_log(
        installer,
        log_path,
        "/VERYSILENT",
        "/SUPPRESSMSGBOXES",
        "/NORESTART",
        "/NOCANCEL",
        "/NOICONS",
        "/SP-",
        f"/DIR={install_directory}",
        f"/LOG={log_path}",
    )


def _run_with_inno_log(executable: Path, log_path: Path, *arguments: str) -> None:
    try:
        _run_hidden(executable, *arguments)
    except RuntimeError:
        if log_path.is_file():
            print(f"--- {log_path.name} ---", file=sys.stderr)
            print(log_path.read_text(encoding="utf-8-sig", errors="replace"), file=sys.stderr)
            print(f"--- end {log_path.name} ---", file=sys.stderr)
        else:
            print(f"Inno Setup did not create the expected log: {log_path}", file=sys.stderr)
        raise


def _write_upgrade_marker(database: Path) -> None:
    with sqlite3.connect(database) as connection:
        connection.execute(
            "INSERT OR REPLACE INTO settings(key, value_json, updated_at) VALUES (?, ?, ?)",
            ("installer_upgrade_smoke", '{"preserved":true}', "now"),
        )


def _run_upgraded_application(
    install_directory: Path,
    database: Path,
    working_directory: Path,
) -> None:
    environment = dict(os.environ)
    environment["LOCALAPPDATA"] = str(database.parents[2])
    process = subprocess.Popen(  # noqa: S603 - fixed verified executable, no shell
        [str(install_directory / "AI Laptop Hunter.exe")],
        cwd=working_directory,
        env=environment,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    try:
        time.sleep(2)
        exit_code = process.poll()
        if exit_code is not None:
            raise RuntimeError(f"Upgraded application exited early with code {exit_code}")
    finally:
        _stop_process(process)


def _stop_process(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def _verify_upgrade_marker(database: Path) -> None:
    with sqlite3.connect(database) as connection:
        integrity = connection.execute("PRAGMA integrity_check").fetchone()
        marker = connection.execute(
            "SELECT value_json FROM settings WHERE key = 'installer_upgrade_smoke'"
        ).fetchone()
    if integrity != ("ok",):
        raise RuntimeError(f"Preserved database failed integrity check: {integrity}")
    if marker != ('{"preserved":true}',):
        raise RuntimeError("Upgrade did not preserve the isolated user-data marker")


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
